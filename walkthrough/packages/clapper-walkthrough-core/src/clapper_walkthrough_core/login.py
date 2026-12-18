"""Login screens. The person logs in themselves, in the live-view tab; we only need to know:

- is this a login screen, and which kinds it offers (so the chat can say the right thing),
- when they are past it (so the agent can take over),
- whether a magic link they pasted into the chat may be opened in the session's browser.

Passwords and codes are never asked for or seen here: we read the page's forms, not what is typed in them.
"""

from __future__ import annotations

import re
import time
from collections.abc import Awaitable, Callable, Iterable
from html.parser import HTMLParser
from typing import Literal, Protocol
from urllib.parse import SplitResult, urlsplit

from .psl import registrable, same_site

LoginKind = Literal["password", "code", "link", "sso"]
ORDER: tuple[LoginKind, ...] = ("password", "code", "link", "sso")

AUTH_HOSTS = (
    "accounts.google.com",
    "login.microsoftonline.com",
    "login.live.com",
    "appleid.apple.com",
    "github.com",
    "auth0.com",
    "okta.com",
)
LINK_WORDS = re.compile(
    r"magic link|sign[- ]?in link|log[- ]?in link|login link|email me a link|send (?:me )?a link|send link"
)
SSO_WORDS = re.compile(
    r"(?:continue|sign in|log in|login|sign up) with (?:google|microsoft|apple|github|sso|okta)"
)
CODE_NAMES = re.compile(r"otp|totp|one.?time|code|2fa|mfa|verification", re.IGNORECASE)
CODE_WORDS = re.compile(
    r"two.?factor|2.?step|two.?step|verification code|security code|authentication code|"
    r"one.?time (?:pass)?code|enter (?:the|your) (?:\d.?digit )?code|\d.?digit code|authenticator app|"
    r"verify (?:it'?s you|your identity)"
)
CHECK_EMAIL = re.compile(
    r"check your (?:email|inbox)|"
    r"we(?:'ve| have)? (?:just )?(?:sent|emailed) (?:you )?(?:a |an |the )?"
    r"(?:sign.?in |log.?in |magic |login )?(?:link|email|code)|link (?:has )?expired|"
    r"link is (?:invalid|no longer valid)|expired link"
)
SIGN_IN_WORDS = re.compile(r"\b(?:sign in|log in|login|welcome back|continue with email)\b")
HUMAN_CHECK = re.compile(
    r"captcha|verify you are (?:a )?human|are you (?:a )?human|i'?m not a robot|checking your browser"
)
_QUOTES = str.maketrans({"\u2019": "'", "\u2018": "'", "\u02bc": "'", "\u201c": '"', "\u201d": '"'})
SHORT_PAGE = 1500
"""a sign-in step's page is short: the word rules apply only there, never to a page of the app that happens
to say "we sent" or has a promo code box"""


HIDDEN_TEXT = frozenset({"script", "style", "noscript", "template"})
"""text no one reads on the page: an inline JSON blob or a stylesheet made a short "Check your email" or
code page look long, so it read as logged in"""


CAPTCHA_WIDGET = re.compile(r"recaptcha|hcaptcha|h-captcha|challenges\.cloudflare\.com|turnstile", re.I)
"""a human-check widget, read from a tag's src, class or id only: an app's own script that merely mentions
recaptcha (a settings page about it) made every page of it a login screen"""


class _Forms(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.inputs: list[dict[str, str]] = []
        self.text: list[str] = []
        self.hidden = 0
        self.widget = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if any(k in ("src", "class", "id") and v and CAPTCHA_WIDGET.search(v) for k, v in attrs):
            self.widget = True
        if tag == "input":
            self.inputs.append({k: (v or "") for k, v in attrs})
        elif tag in HIDDEN_TEXT:
            self.hidden += 1

    def handle_endtag(self, tag: str) -> None:
        if tag in HIDDEN_TEXT and self.hidden:
            self.hidden -= 1

    def handle_data(self, data: str) -> None:
        if not self.hidden:
            self.text.append(data)


def _on_auth_host(url: str) -> bool:
    host = (urlsplit(url).hostname or "").lower()
    return any(host == h or host.endswith("." + h) for h in AUTH_HOSTS)


def login_kinds(html: str, url: str) -> list[LoginKind]:
    """The ways this page lets someone log in, in ORDER; empty when it is not a login screen."""
    p = _Forms()
    p.feed(html)
    # curly apostrophes and quotes read as straight ones ("we’ve sent", "verify it’s you")
    text = " ".join(" ".join(p.text).lower().translate(_QUOTES).split())
    types = {i.get("type", "text").lower() for i in p.inputs}
    found: set[LoginKind] = set()
    if "password" in types:
        found.add("password")
    for i in p.inputs:
        named = " ".join(i.get(k, "") for k in ("name", "id", "autocomplete"))
        short = i.get("maxlength", "").isdigit() and int(i["maxlength"]) <= 8
        if i.get("autocomplete") == "one-time-code" or (
            CODE_NAMES.search(named) and (short or i.get("inputmode") == "numeric")
        ):
            found.add("code")
    if "email" in types and "password" not in found and LINK_WORDS.search(text):
        found.add("link")
    if SSO_WORDS.search(text) or _on_auth_host(url):
        found.add("sso")
    # 2026-12-17 sweep: these sign-in steps were read as "logged in" (and the login kept mid-way)
    short = len(text) <= SHORT_PAGE
    boxes = sum(
        1
        for i in p.inputs
        if i.get("maxlength") == "1" and i.get("type", "text").lower() in ("text", "tel", "number")
    )
    if boxes >= 4 or (
        short
        and CODE_WORDS.search(text)
        and any(
            CODE_NAMES.search(" ".join(i.get(k, "") for k in ("name", "id", "autocomplete", "placeholder")))
            or i.get("type", "text").lower() in ("text", "tel", "number")
            for i in p.inputs
        )
    ):
        found.add("code")
    if short and CHECK_EMAIL.search(text):
        found.add("link")  # an email on its way, or a link that no longer works: still signing in
    emailish = any(
        i.get("type", "").lower() == "email"
        or re.search(r"email|username|login", i.get("name", "") + i.get("autocomplete", ""), re.I)
        for i in p.inputs
    )
    if short and emailish and not found and SIGN_IN_WORDS.search(text):
        found.add("password")  # email first: the password (or the sign-in provider) comes next
    if short and (HUMAN_CHECK.search(text) or p.widget):
        found.add("password")  # a check before signing in: the person gets through it in the window
    if any(i.get("name", "") in ("SAMLRequest", "SAMLResponse") for i in p.inputs):
        found.add("sso")  # a sign-in provider handing the person back to the app
    return [k for k in ORDER if k in found]


class PageLike(Protocol):
    @property
    def url(self) -> str: ...

    async def content(self) -> str: ...


async def wait_until_logged_in(
    page: PageLike,
    *,
    idle_timeout_s: float = 900,
    poll_s: float = 2.0,
    now: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], Awaitable[None]] | None = None,
) -> bool:
    """True once two polls in a row show no login screen (a redirect never counts as logged in);
    False when the person has not got through within ``idle_timeout_s``."""
    if sleep is None:
        import asyncio

        sleep = asyncio.sleep
    start, clear = now(), 0
    while now() - start < idle_timeout_s:
        url = page.url
        try:
            html = await page.content()
        except Exception:  # the page is mid-navigation
            html, clear = "", -1
        if clear >= 0 and not login_kinds(html, url):
            clear += 1
            if clear >= 2:
                return True
        else:
            clear = 0
        await sleep(poll_s)
    return False


LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
"""an app on this machine (a local test app): its own plain-http links are its own site too"""


class LinkRefusedError(ValueError):
    """A pasted link that is not an https link on the app's own domain (or, for an app on this machine, a
    link to that same local address)."""


def _base(host: str) -> str:
    """The site ``host`` belongs to: its registrable domain by the Public Suffix List (app.acme.co.uk ->
    acme.co.uk; myapp.vercel.app stays itself), or the host itself when it has none (an IP, localhost)."""
    return registrable(host) or host.lower()


def check_pasted_link(link: str, app_url: str, seen_hosts: Iterable[str] = ()) -> str:
    """The link, trimmed, if it may be opened in the session's browser; refuses anything else. Allowed: https
    links on the app's own site (its registrable domain by the Public Suffix List; exactly its host when it
    has none), on a host this login's own redirects went through (``seen_hosts``: the sign-in provider the
    app sent the person to), or, for an app on this machine, its own local address."""
    link = link.strip()
    u, app = urlsplit(link), urlsplit(app_url)
    host, app_host = (u.hostname or "").lower(), (app.hostname or "").lower()
    port, app_port = _port(u), _port(app)
    if port is None or app_port is None:
        raise LinkRefusedError("paste the link from the login email as it is")
    # an app on this machine: only its own address, port included (another port is another program on it)
    local = app.scheme == "http" and app_host in LOCAL_HOSTS and host == app_host and port == app_port
    if (u.scheme != "https" and not (local and u.scheme == "http")) or not host or not app_host:
        raise LinkRefusedError("paste the https link from the login email")
    if not (same_site(host, app_host) or host in {h.lower() for h in seen_hosts if h}):
        raise LinkRefusedError(f"that link is not for {_base(app_host)}")
    if not local and port not in (443, app_port):  # the site's own https port, or the app's
        raise LinkRefusedError(f"that link is not for {_base(app_host)}")
    return link


def _port(u: SplitResult) -> int | None:
    """The port a link goes to (its scheme's own when it names none); None when the port isn't a number."""
    try:
        return u.port or (443 if u.scheme == "https" else 80)
    except ValueError:
        return None
