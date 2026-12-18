"""Whole-page readiness: before every action and before a step or the take ends, the page (and every frame
it shows, cross-origin embeds included) has finished loading and stopped moving.

Ready means, all at once and held for :data:`QUIET_S`:

* no loading sign anywhere on screen, in the page or in any visible frame: a spinner or loader, a
  skeleton or shimmer, ``role=progressbar`` or ``<progress>``, ``aria-busy=true``, a short "Loading…" /
  "Please wait" text (:data:`PROBE_JS`);
* the images in view have loaded and no web font is still loading;
* the step's expected content (optional: :attr:`steps.Step.expect`, text the explore pass saw on the page
  when the step was done) shows in the page or a frame;
* the DOM has been quiet (no change in any frame) and the network idle (no request in flight) for
  :data:`QUIET_S`, and every frame's document is complete. These three are "soft": a page that never
  stops (a ticking clock, a long poll, analytics) counts as settled after :data:`SOFT_S` when nothing
  else says it is loading.

A page that isn't ready within the timeout (:func:`timeout_s`, 30 s unless the host sets it) is never
recorded as done: the explore pass and the take ask the person (wait longer, or try again).

Every frame is read through Playwright's own frame list: over CDP that includes out-of-process (cross-origin)
frames, the same way the HTML recorder reaches them. A frame too small to see (trackers) is skipped.
"""

from __future__ import annotations

import asyncio
import contextlib
import time
import weakref
from dataclasses import asdict, dataclass, field
from typing import Any, Final
from urllib.parse import urlsplit

from playwright.async_api import Frame, Page, Request

from . import config

QUIET_S: Final = 1.0
"""how long the page must stay ready (and the DOM quiet, the network idle) before it counts"""
SOFT_S: Final = 8.0
"""after this, a DOM that keeps changing or a network that never idles no longer holds the page up, as long
as nothing on screen says it is loading"""
LONG_REQUEST_S: Final = 6.0
"""a request in flight longer than this is a stream or a long poll, not the page loading"""
POLL_S: Final = 0.25
HOLD_S: Final = 1.5
"""a result that arrived late is held this long on screen before the next action"""
END_HOLD_S: Final = 1.75
"""the take's last result is held this long before it ends"""
LATE_S: Final = 1.5
"""waiting longer than this for the page means its content arrived late: hold it (:data:`HOLD_S`)"""
_STREAMS: Final = frozenset({"websocket", "eventsource", "ping", "beacon"})


def timeout_s() -> float:
    """How long a page may take to be ready (:attr:`.config.Config.ready_timeout_s`, 30 s unless the host
    says otherwise; at least 1 s)."""
    return max(1.0, float(config.current().ready_timeout_s))


# Runs in every frame. Installs a MutationObserver once (window.__wtMut) and returns what still says the
# frame is loading, how long its DOM has been quiet, and whether `expect` (normalised) is in its text.
PROBE_JS: Final = r"""(expect) => {
  const W = window, D = document;
  if (!W.__wtMut) {
    W.__wtMut = { t: Date.now() };
    try {
      new MutationObserver(() => { W.__wtMut.t = Date.now(); })
        .observe(D, { subtree: true, childList: true, attributes: true, characterData: true });
    } catch (e) {}
  }
  const vw = innerWidth, vh = innerHeight;
  const shown = (el) => {
    const r = el.getBoundingClientRect();
    if (r.width < 4 || r.height < 4) return false;
    if (r.bottom <= 0 || r.right <= 0 || r.top >= vh || r.left >= vw) return false;
    const opts = { checkOpacity: true, checkVisibilityCSS: true };
    if (el.checkVisibility && !el.checkVisibility(opts)) return false;
    const s = getComputedStyle(el);
    return s.visibility !== 'hidden' && s.display !== 'none' && +s.opacity > 0.05;
  };
  const label = (el) => {
    const c = (el.getAttribute('class') || '').trim().split(/\s+/).slice(0, 2).join('.');
    const role = el.getAttribute('role');
    return el.tagName.toLowerCase() + (c ? '.' + c : '') + (role ? '[role=' + role + ']' : '');
  };
  const LOADING_CLASS =
    /spinner|skeleton|shimmer|loading|loader(?!s?-?(wrap|container)\b)|^animate-(spin|pulse)$|^spin$/i;
  const NOT_LOADING = /loaded|lazyload|preload|no-?load|unload|download|upload/i;
  const signs = [];
  const sel = '[role=progressbar], progress, [aria-busy=true], [class*=spin i], [class*=load i], '
    + '[class*=skeleton i], [class*=shimmer i], [class*=animate-pulse i]';
  for (const el of D.querySelectorAll(sel)) {
    if (signs.length >= 5) break;
    let why = '';
    if (el.getAttribute('role') === 'progressbar' || el.tagName === 'PROGRESS') {
      // a bar at a value is content (a usage meter) or moving (the DOM isn't quiet); one with no value
      // is the "working on it" kind
      const now = el.getAttribute('aria-valuenow') ?? el.getAttribute('value');
      if (now !== null && now !== '') continue;
      why = 'progress bar';
    } else if (el.getAttribute('aria-busy') === 'true') {
      why = 'busy';
    } else {
      const tokens = (el.getAttribute('class') || '').split(/\s+/);
      if (!tokens.some((t) => t && LOADING_CLASS.test(t) && !NOT_LOADING.test(t))) continue;
      // a loader holds no content of its own: a box with words in it only carries a leftover class
      if ((el.innerText || '').trim().length > 20) continue;
      why = /skeleton|shimmer|pulse/i.test(el.getAttribute('class')) ? 'skeleton' : 'spinner';
      if (why === 'skeleton') {  // a small pulsing dot is a "live" mark, not a placeholder
        const r = el.getBoundingClientRect();
        if (r.width < 16 || r.height < 8) continue;
      }
    }
    if (shown(el)) signs.push(why + ' (' + label(el) + ')');
  }
  if (signs.length < 5 && D.body) {
    const walker = D.createTreeWalker(D.body, NodeFilter.SHOW_TEXT);
    const LOADING_TEXT =
      /^(loading|loading data|please wait|fetching|one moment|just a moment)(\.{3}|…|\.)?$/i;
    let n = 0;
    while (walker.nextNode() && n < 20000) {
      n += 1;
      const t = walker.currentNode.nodeValue.trim();
      if (t.length < 4 || t.length > 30 || !LOADING_TEXT.test(t)) continue;
      const el = walker.currentNode.parentElement;
      if (el && shown(el)) { signs.push('"' + t + '" text'); break; }
    }
  }
  let images = 0;
  for (const img of D.images) if (!img.complete && shown(img)) images += 1;
  let seen = null;
  if (expect) {
    const norm = (s) => (s || '').replace(/\s+/g, ' ').trim().toLowerCase();
    seen = norm(D.body ? D.body.innerText : '').includes(norm(expect));
  }
  return {
    signs, images,
    fonts: D.fonts ? D.fonts.status === 'loading' : false,
    state: D.readyState,
    quiet_ms: Date.now() - W.__wtMut.t,
    seen,
  };
}"""


class NetWatch:
    """The page's requests in flight (every frame's, cross-origin ones too) and when the last one ended."""

    def __init__(self, page: Page) -> None:
        self.inflight: dict[Request, float] = {}
        self.last = time.monotonic()
        page.on("request", self._start)
        page.on("requestfinished", self._end)
        page.on("requestfailed", self._end)

    def _start(self, r: Request) -> None:
        with contextlib.suppress(Exception):
            if r.resource_type in _STREAMS:
                return
        self.inflight[r] = time.monotonic()
        self.last = time.monotonic()

    def _end(self, r: Request) -> None:
        self.inflight.pop(r, None)
        self.last = time.monotonic()

    def pending(self, now: float | None = None) -> int:
        now = time.monotonic() if now is None else now
        return sum(1 for t in self.inflight.values() if now - t < LONG_REQUEST_S)

    def idle_s(self, now: float | None = None) -> float:
        now = time.monotonic() if now is None else now
        return 0.0 if self.pending(now) else now - self.last


_WATCHES: weakref.WeakKeyDictionary[Page, NetWatch] = weakref.WeakKeyDictionary()


def watch(page: Page) -> NetWatch:
    """The page's network watch, started on first use (call it early: it only sees requests after)."""
    w = _WATCHES.get(page)
    if w is None:
        w = _WATCHES[page] = NetWatch(page)
    return w


@dataclass
class Probe:
    """One look at the whole page: what still says it is loading (``signs``: where and what) and the soft
    signals."""

    signs: list[str] = field(default_factory=list)
    quiet_s: float = 0.0
    """the least quiet frame's quiet time"""
    idle_s: float = 0.0
    complete: bool = True
    expect_seen: bool | None = None
    frames: int = 1

    @property
    def hard_ok(self) -> bool:
        return not self.signs and self.expect_seen is not False

    def soft_ok(self, quiet: float = QUIET_S) -> bool:
        return self.quiet_s >= quiet and self.idle_s >= min(quiet, 0.5) and self.complete


def _where(frame: Frame, main: Frame) -> str:
    if frame == main:
        return "the page"
    host = urlsplit(frame.url).hostname or frame.url[:60]
    return f"the frame from {host}"


async def _visible(frame: Frame) -> bool:
    """A child frame big enough to see (trackers and hidden frames are skipped)."""
    try:
        el = await frame.frame_element()
        box = await el.bounding_box()
    except Exception:
        return False
    return bool(box and box["width"] >= 4 and box["height"] >= 4)


async def probe(page: Page, expect: str = "") -> Probe:
    """Read every visible frame once."""
    out = Probe(idle_s=watch(page).idle_s(), frames=0)
    main = page.main_frame
    seen_any = False
    quiet: list[float] = []
    for frame in list(page.frames):
        if frame.is_detached() or (frame != main and not await _visible(frame)):
            continue
        try:
            got: dict[str, Any] = await frame.evaluate(PROBE_JS, expect or "")
        except Exception:  # navigating, or gone between the list and the read: the next poll reads it
            if frame == main:
                out.signs.append("the page is changing")
            continue
        out.frames += 1
        where = _where(frame, main)
        out.signs += [f"{s} in {where}" for s in got.get("signs") or []]
        if int(got.get("images") or 0):
            out.signs.append(f"{got['images']} image(s) loading in {where}")
        if got.get("fonts"):
            out.signs.append(f"fonts loading in {where}")
        quiet.append(float(got.get("quiet_ms") or 0) / 1000)
        if got.get("state") != "complete":
            out.complete = False
        seen_any = seen_any or bool(got.get("seen"))
    out.quiet_s = min(quiet) if quiet else 0.0
    if expect:
        out.expect_seen = seen_any
    return out


@dataclass
class Readiness:
    ready: bool
    waited_s: float
    signs: list[str] = field(default_factory=list)
    """what still said it was loading at the end (empty when ready)"""
    expect: str = ""
    expect_seen: bool | None = None
    settled: str = "quiet"
    """``quiet`` (DOM quiet and network idle) or ``busy`` (accepted after :data:`SOFT_S` with nothing
    loading)"""

    def what(self) -> str:
        """What held it up, for the person ("a spinner in the frame from charts.example.com")."""
        bits = list(self.signs)
        if self.expect and self.expect_seen is False:
            bits.append(f'"{self.expect}" not shown yet')
        return "; ".join(bits[:3]) or "the page kept changing"

    def as_json(self) -> dict[str, Any]:
        return asdict(self)


async def wait_ready(
    page: Page,
    *,
    expect: str = "",
    timeout: float | None = None,
    quiet: float = QUIET_S,
    soft: float = SOFT_S,
    poll: float = POLL_S,
    expect_grace: float | None = None,
) -> Readiness:
    """Wait until the whole page is ready (see the module); never longer than ``timeout``. ``ready`` False:
    it wasn't (``signs`` says what still showed). ``expect_grace``: give up on ``expect`` once everything
    else has been ready this long (the explore pass checking text the agent proposed; the take waits for
    it the whole timeout)."""
    limit = timeout_s() if timeout is None else timeout
    watch(page)
    t0 = time.monotonic()
    hard_since: float | None = None
    calm_since: float | None = None
    last = Probe()
    while True:
        now = time.monotonic()
        try:
            last = await probe(page, expect)
        except Exception:
            last = Probe(signs=["the page is changing"])
        now = time.monotonic()
        if last.hard_ok:
            hard_since = now if hard_since is None else hard_since
            held = now - hard_since
            if held >= quiet and last.soft_ok(quiet):
                return Readiness(True, round(now - t0, 2), [], expect, last.expect_seen, "quiet")
            if held >= quiet and now - t0 >= soft:
                return Readiness(True, round(now - t0, 2), [], expect, last.expect_seen, "busy")
        else:
            hard_since = None
        calm = not last.signs and last.expect_seen is False
        calm_since = (now if calm_since is None else calm_since) if calm else None
        if expect_grace is not None and calm_since is not None and now - calm_since >= expect_grace:
            return Readiness(False, round(now - t0, 2), [], expect, False)
        if now - t0 >= limit:
            signs = list(last.signs)
            if last.hard_ok and not last.soft_ok(quiet):
                signs.append("the page kept changing")
            return Readiness(False, round(now - t0, 2), signs, expect, last.expect_seen)
        await asyncio.sleep(poll)


def slow_question(what: str, waited_s: float, where: str = "The page") -> str:
    """The question the person gets when a page isn't ready in time."""
    return f"{where} is still loading after {round(waited_s)} s ({what}). Wait longer, or try again?"


SLOW_OPTIONS: Final = [
    {"value": "wait", "label": "Wait longer"},
    {"value": "retry", "label": "Try again"},
    {"value": "stop", "label": "Stop"},
]
"""the answers to :func:`slow_question` (a ``stuck`` card with these options)"""
