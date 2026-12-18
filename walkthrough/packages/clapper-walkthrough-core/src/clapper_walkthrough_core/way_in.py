"""Finding the way in when the address doesn't open on a login form.

A person often gives the app's marketing site (acme.com), a page that only has a "Log in" link, or an app
page that shows a splash. Before asking them, the walkthrough tries by itself:

1. **Look** (:func:`look`): the page's visible text and its links and buttons, one ``evaluate``.
2. **Inside already?** (:func:`verdict`): cheap signals first. A "Log out" with no "Log in" is the app; a
   "Log in" link, or the words of a marketing page (pricing, sign up, book a demo…), is a public page; a
   kept login on a page with neither reads as inside. Anything else is unclear, and only then one small
   model call decides (:func:`classify`).
3. **Follow** (:func:`follow`): a visible "Log in / Sign in / Go to app / Dashboard" link or button, up to
   :data:`HOPS` hops, only on the app's own registrable domain (acme.com, app.acme.com: never off-site; a
   new address also passes the public-address check), until a login form shows.

When none of it finds a login, the host asks the person (a ``stuck`` question): an address
(:func:`answer_url`, the same domain or its sign-in provider only) or steps, which the explore engine
follows (:func:`.explore.follow_steps`).
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Final, Literal
from urllib.parse import urlsplit

from . import prompts, psl
from .login import AUTH_HOSTS, _base, login_kinds
from .ports import LlmClient, Prompts

log = logging.getLogger(__name__)

HOPS: Final = 2
"""how many links it follows by itself looking for the login form"""
HAIKU: Final = "claude-haiku-5-5"
"""the inside-or-not check when the cheap signals can't tell (a small call)"""

Verdict = Literal["inside", "public"]

# the words of a link or button that leads into the app, best first
ENTRY: Final = (
    re.compile(r"^(?:log ?in|login|sign ?in|signin)$"),
    re.compile(r"^(?:log ?in|login|sign ?in)\b.{0,30}$"),
    re.compile(r"^(?:customer|member|client|user|account) (?:log ?in|login|sign ?in)$"),
    re.compile(r"^(?:go to|open|launch|enter) (?:the )?(?:app|dashboard|console|workspace)$"),
    re.compile(r"^(?:my )?(?:dashboard|account|console)$"),
    re.compile(r"^(?:app|web app)$"),
)
NOT_ENTRY: Final = re.compile(r"sign ?up|register|create|free trial|get started|demo|forgot|reset|help")
LOGOUT: Final = re.compile(r"\b(?:log ?out|logout|sign ?out|signout)\b")
MARKETING: Final = (
    re.compile(r"\bpricing\b"),
    re.compile(r"\bsign ?up\b"),
    re.compile(r"\bget started\b"),
    re.compile(r"\b(?:book|request|schedule|get) a demo\b"),
    re.compile(r"\bstart (?:your |a )?free trial\b|\btry (?:it )?(?:for )?free\b"),
    re.compile(r"\bcontact sales\b"),
    re.compile(r"\btrusted by\b|\btestimonials?\b|\bcustomer stories\b"),
    re.compile(r"\bcareers\b|\bblog\b"),
)

# the page's visible text and its links and buttons; each one marked so it can be clicked again
LOOK_JS: Final = """() => {
  const vis = (el) => { const r = el.getBoundingClientRect(); const s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const text = (s) => (s || '').replace(/\\s+/g, ' ').trim();
  const out = [];
  const els = document.querySelectorAll('a[href], button, [role=button], [role=link], input[type=submit]');
  let i = 0;
  for (const el of els) {
    if (!vis(el)) continue;
    const t = text(el.getAttribute('aria-label') || el.innerText || el.value || el.title || '');
    if (!t || t.length > 60) continue;
    el.dataset.wtEntry = String(i);
    out.push({i, text: t, href: el.tagName === 'A' ? el.href : ''});
    i += 1;
    if (i >= 300) break;
  }
  const body = document.body ? document.body.innerText : '';
  return {url: location.href, text: body.slice(0, 20000), entries: out};
}"""


@dataclass
class Entry:
    i: int
    text: str
    href: str = ""


@dataclass
class Look:
    url: str
    text: str
    entries: list[Entry] = field(default_factory=list)


async def look(page: Any) -> Look:
    """The page as :func:`verdict` and :func:`follow` read it."""
    d = await page.evaluate(LOOK_JS)
    d = d if isinstance(d, dict) else {}
    entries = [
        Entry(int(e.get("i", 0)), str(e.get("text") or ""), str(e.get("href") or ""))
        for e in d.get("entries") or []
        if isinstance(e, dict)
    ]
    return Look(str(d.get("url") or page.url), str(d.get("text") or ""), entries)


def same_site(url: str, app_url: str) -> bool:
    """``url`` is on the app's registrable domain (acme.com, app.acme.com) over http(s)."""
    u = urlsplit(url)
    host, app_host = (u.hostname or "").lower(), (urlsplit(app_url).hostname or "").lower()
    if u.scheme not in ("http", "https") or not host or not app_host:
        return False
    return psl.same_site(host, app_host)


def auth_host(url: str) -> bool:
    """A sign-in provider's page (Google, Microsoft, Okta…): off-site, but where a login can live."""
    host = (urlsplit(url).hostname or "").lower()
    return any(host == h or host.endswith("." + h) for h in AUTH_HOSTS)


def _rank(text: str) -> int | None:
    t = " ".join(text.lower().replace("→", " ").replace("›", " ").split()).strip(" .!")
    if NOT_ENTRY.search(t):
        return None
    for n, rx in enumerate(ENTRY):
        if rx.search(t):
            return n
    return None


def _ranked(lk: Look, app_url: str, tried: set[str]) -> list[tuple[int, Entry]]:
    ranked: list[tuple[int, int, Entry]] = []
    for e in lk.entries:
        r = _rank(e.text)
        if r is None or (e.href and not same_site(e.href, app_url)):
            continue
        key = e.href or e.text.lower()
        if key in tried or (e.href and e.href.split("#")[0] == lk.url.split("#")[0]):
            continue
        ranked.append((r, 0 if e.href else 1, e))
    ranked.sort(key=lambda x: (x[0], x[1]))
    return [(r, e) for r, _, e in ranked]


def entries_in(lk: Look, app_url: str, tried: set[str] | None = None) -> list[Entry]:
    """The links and buttons that lead in, best first: on the app's own domain (a button has no address: it
    is checked after it is pressed), not tried before."""
    return [e for _, e in _ranked(lk, app_url, tried or set())]


LEADS_IN: Final = 3
"""ranks up to this one (log in, sign in, go to app) only show on a page outside the app; "Dashboard" or
"Account" can be the app's own menu"""


def verdict(lk: Look, app_url: str, kept: bool) -> Verdict | None:
    """Inside the app, on a public page, or None when the cheap signals can't tell."""
    text = " ".join(lk.text.lower().split())
    way_in = any(r <= LEADS_IN for r, _ in _ranked(lk, app_url, set()))
    marketing = sum(1 for rx in MARKETING if rx.search(text))
    if LOGOUT.search(text) and not way_in:
        return "inside"
    if way_in or marketing >= 2:
        return "public"
    if kept:
        return "inside"
    return None


async def follow(
    page: Any,
    app_url: str,
    *,
    check: Callable[[str], object],
    settle: Callable[[Any], Any],
    hops: int = HOPS,
) -> bool:
    """Follow the page's way in (a "Log in" link or button) up to ``hops`` times; True once a login form
    shows. ``check`` refuses an address that isn't public (it raises); a button that lands off-site (not
    the app's domain nor a sign-in provider) is gone back from."""
    tried: set[str] = set()
    for _ in range(hops):
        lk = await look(page)
        picks = entries_in(lk, app_url, tried)
        if not picks:
            return False
        e = picks[0]
        tried.add(e.href or e.text.lower())
        before = page.url
        if e.href:
            try:
                check(e.href)
            except Exception as err:  # not a public address: not followed
                log.info("way in %s not followed: %s", e.href, err)
                continue
            await page.goto(e.href, wait_until="domcontentloaded")
        else:
            await page.locator(f'[data-wt-entry="{e.i}"]').click(timeout=15000)
        await settle(page)
        if not (same_site(page.url, app_url) or auth_host(page.url)):
            await page.goto(before, wait_until="domcontentloaded")  # never off-site
            await settle(page)
            continue
        if login_kinds(await page.content(), page.url):
            return True
    return False


class UrlRefusedError(ValueError):
    """An address the person sent that may not be opened."""


_URL = re.compile(
    r"https?://[^\s<>\"']+|(?<![@\w.-])(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,24}(?::\d+)?(?:/[^\s<>\"']*)?",
    re.IGNORECASE,
)


def url_in(text: str) -> str | None:
    """The address in the person's answer when the answer is an address (a few words around it allowed:
    "it's at app.acme.com/login"); None when it reads as steps."""
    t = text.strip()
    m = _URL.search(t)
    if m is None:
        return None
    rest = (t[: m.start()] + t[m.end() :]).strip(" .,:;!-")
    if len(rest.split()) > 4:  # "click Sign in at the top right of acme.com": steps that name the site
        return None
    url = m.group(0).rstrip(".,;:!?)")
    return url if "://" in url else f"https://{url}"


def answer_url(url: str, app_url: str, check: Callable[[str], object]) -> str:
    """The address, if it may be opened: on the app's own domain or a sign-in provider's, and public."""
    if not (same_site(url, app_url) or auth_host(url)):
        base = _base((urlsplit(app_url).hostname or "").lower())
        host = urlsplit(url).hostname or url
        raise UrlRefusedError(
            f"I can only open pages of {base} (or its sign-in provider), so I didn't open {host}."
        )
    try:
        check(url)
    except Exception as e:
        raise UrlRefusedError(f"I can't open that address: {e}.") from e
    return url


CLASSIFY_SYSTEM: Final = prompts.CLASSIFY
CLASSIFY_SCHEMA: Final = {
    "type": "object",
    "properties": {"inside": {"type": "boolean"}, "why": {"type": "string"}},
    "required": ["inside", "why"],
    "additionalProperties": False,
}


def classify(lk: Look, llm: LlmClient, meta: Any, prompts_: Prompts | None = None) -> tuple[bool, float]:
    """One small model call: is this page inside the app? Returns (inside, USD it cost). ``prompts_``: the
    host's prompts (:mod:`.prompts`)."""
    from .script import ask_json

    user = (
        f"Address: {lk.url}\n\nLinks and buttons: "
        + ", ".join(e.text for e in lk.entries[:60])
        + f"\n\nThe page's text:\n<page>\n{lk.text[:4000]}\n</page>"
    )
    system = (prompts_ or prompts.OPEN).get("way_in.classify")
    d, usd = ask_json(llm, "walkthrough-way-in", "way-in.v1", HAIKU, system, user, CLASSIFY_SCHEMA, meta, 200)
    return bool(d.get("inside")), usd


__all__ = [
    "HAIKU",
    "HOPS",
    "Entry",
    "Look",
    "UrlRefusedError",
    "answer_url",
    "auth_host",
    "classify",
    "entries_in",
    "follow",
    "look",
    "same_site",
    "url_in",
    "verdict",
]
