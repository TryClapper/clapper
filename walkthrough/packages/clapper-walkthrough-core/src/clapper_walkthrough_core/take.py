"""The recorded take: replay the kept steps at a steady pace in a fresh, recorded session.

The browser provider records the session (its reference video). Its clock isn't ours, so the take starts
with a sync mark: the page
flashes solid magenta for a moment, at a time read from the browser's own clock. Finding that flash in the
recording gives the offset for every event; the take is trimmed to start just after it.

Every event (click, type, point) is stamped with the browser's clock and its box on screen, in video
pixels, so zooms and the voice land on the exact action.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import shutil
import subprocess
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Final

from playwright.async_api import Locator, Page

from . import page as pg
from . import ready as rd
from .ports import StepLook, TakeRecorder
from .steps import Step, Steps

SCALE = 1.0  # with page zoom, element boxes are already in video pixels
MARK = (255, 0, 255)
MARK_S = 0.6

# Sets the value through the element's native setter and fires input events, so React/Vue/plain inputs
# all see every character as if typed (a key press sent from here is a ~0.1-1 s round trip each).
TYPE_IN_PAGE = """async (el, {text, delay}) => {
  const proto = el instanceof HTMLTextAreaElement
    ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
  const set = Object.getOwnPropertyDescriptor(proto, "value").set;
  el.focus();
  set.call(el, "");
  el.dispatchEvent(new InputEvent("input", {bubbles: true}));
  const start = Date.now();
  for (const ch of text) {
    set.call(el, el.value + ch);
    el.dispatchEvent(new InputEvent("input", {bubbles: true, data: ch, inputType: "insertText"}));
    await new Promise((r) => setTimeout(r, delay));
  }
  el.dispatchEvent(new Event("change", {bubbles: true}));
  return {start, end: Date.now()};
}"""

# Every real press, pointer arrival and key is stamped inside the page with the page's own clock (a command
# from here reaches the page 0.1-1.3 s after we send it, so stamping on our side drifts). sessionStorage
# keeps the stamp across a same-site page change that the press itself causes.
STAMP_INIT = """(() => {
  const put = (k) => { try { sessionStorage.setItem('wt_' + k, String(Date.now())); } catch (e) {} };
  addEventListener('pointerdown', () => put('down'), true);
  addEventListener('pointermove', () => put('move'), true);
  addEventListener('keydown', () => put('key'), true);
})()"""
CLEAR_JS = "() => { for (const k of ['down','move','key']) sessionStorage.removeItem('wt_' + k); }"
READ_JS = "(k) => { const v = sessionStorage.getItem('wt_' + k); return v ? +v / 1000 : null; }"

FLASH_JS = """async (ms) => {
  const d = document.createElement('div');
  d.style.cssText = 'position:fixed;inset:0;background:#ff00ff;z-index:2147483647';
  document.documentElement.appendChild(d);
  await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
  const at = Date.now();
  await new Promise((r) => setTimeout(r, ms));
  d.remove();
  await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
  return {at, end: Date.now()};
}"""


@dataclass
class Event:
    t: float  # seconds from the start of the trimmed take
    kind: str  # "click" | "type" | "point" | "select" | "press" | "goto" | "scroll" | "end"
    step: int
    why: str
    box: dict[str, float] | None = None  # x, y, width, height in video pixels (1920x1080)
    value: str = ""
    end: float | None = None  # typing: when the last character appeared


class StepNotFoundError(RuntimeError):
    """A kept step's target isn't on the page in the take (the app changed, or a slow load)."""


class SlowPageError(RuntimeError):
    """The page wasn't ready in time (:mod:`.ready`): the take never moves on from, or ends on, a page that
    is still loading. ``step``: the step whose result was loading (0: the first page)."""

    def __init__(self, step: int, where: str, readiness: rd.Readiness, url: str) -> None:
        self.step, self.where, self.readiness, self.url = step, where, readiness, url
        waited = readiness.waited_s
        super().__init__(f"step {step}: {where} still loading after {waited} s: {readiness.what()}")

    def question(self) -> str:
        return rd.slow_question(self.readiness.what(), self.readiness.waited_s, self.where)


def page_name(step: Step | None) -> str:
    """What the person calls the page a step opened ("Analytics"), for the slow-page question."""
    if step is not None and step.action in ("click", "select") and step.name and len(step.name) <= 40:
        return step.name
    return "The page"


async def _now(page: Page) -> float:
    return float(await page.evaluate("Date.now()")) / 1000


async def _box(loc: Locator) -> dict[str, float] | None:
    b = await loc.bounding_box()
    if not b:
        return None
    return {k: round(b[k] * SCALE, 1) for k in ("x", "y", "width", "height")}


async def _target(page: Page, step: Step, wait_s: float = 10.0) -> Locator:
    for _ in range(int(wait_s / 0.5)):
        loc = await pg.find(page, step.role, step.name, step.nth)
        if loc is not None:
            return loc
        await asyncio.sleep(0.5)
    raise StepNotFoundError(f'step {step.n}: no {step.role} "{step.name}" on {page.url}')


async def stamping(page: Page) -> None:
    """Stamp presses in this page and every page after it."""
    await page.context.add_init_script(STAMP_INIT)
    await page.evaluate(STAMP_INIT)


async def _stamp(page: Page, kind: str, fallback: float) -> float:
    """When the page saw the last ``kind`` (down / move / key); ``fallback`` if it can't say."""
    try:
        t = await page.evaluate(READ_JS, kind)
    except Exception:  # the page changed origin: sessionStorage is gone
        t = None
    return float(t) if t else fallback


async def _settled(
    page: Page,
    after: Step | None,
    acted: float | None,
    *,
    pace_s: float,
    timeout: float | None,
    end: bool,
    checks: list[dict[str, Any]] | None,
    look: StepLook | None = None,
) -> None:
    """Wait for the whole page to be ready after ``after`` (its expected content too), hold the settled
    result, then look once more (the step's last moment on screen: :func:`final_check` reads it)."""
    expect = after.expect if after is not None else ""
    r = await rd.wait_ready(page, expect=expect, timeout=timeout)
    with contextlib.suppress(Exception):  # content that arrived late may be laptop-zoom tall: fit it
        if await page.evaluate(pg.FIT_JS):
            r2 = await rd.wait_ready(page, expect=expect, timeout=timeout)
            r = rd.Readiness(r2.ready, round(r.waited_s + r2.waited_s, 2), r2.signs, expect, r2.expect_seen,
                             r2.settled)  # fmt: skip
    if not r.ready:
        raise SlowPageError(after.n if after else 0, page_name(after), r, page.url)
    if end:
        hold = rd.END_HOLD_S
    elif r.waited_s > rd.LATE_S:  # it arrived late: the viewer gets to see it before the next action
        hold = rd.HOLD_S
    else:
        hold = max(0.0, pace_s - (time.monotonic() - acted)) if acted is not None else 0.0
    await asyncio.sleep(hold)
    if after is not None and checks is not None:
        last = await rd.probe(page, expect)
        checks.append({"step": after.n, "waited_s": r.waited_s, "settled": r.settled,
                       "held_s": round(hold, 2), "signs": last.signs, "expect": expect,
                       "expect_seen": last.expect_seen, "host": await _look(page, look)})  # fmt: skip


async def _look(page: Page, look: StepLook | None) -> dict[str, Any]:
    """The host's own look at the settled step (:data:`.ports.StepLook`); never fails the take."""
    if look is None:
        return {}
    try:
        got = await look(page)
    except Exception:
        return {}
    return got if isinstance(got, dict) else {}


async def perform(
    page: Page,
    steps: Steps,
    *,
    pace_s: float = 0.9,
    type_ms: int = 65,
    timeout: float | None = None,
    checks: list[dict[str, Any]] | None = None,
    look: StepLook | None = None,
) -> list[Event]:
    """Replay the kept steps; returns events stamped with the page's own clock (absolute seconds).

    Before every action and before the end, the whole page is ready (:func:`.ready.wait_ready`: every frame,
    no loading sign, quiet, the step's expected content shown), then the result is held; a page not ready in
    ``timeout`` raises :class:`SlowPageError`. ``checks`` gets each step's last look (:func:`final_check`),
    with the host's own (``look``, :data:`.ports.StepLook`) under ``"host"``."""
    events: list[Event] = []
    rd.watch(page)
    prev: Step | None = None
    acted: float | None = None
    pointed = False  # a risky press only pointed at: what came after it may never appear without it
    for step in steps.kept():
        await _settled(page, prev, acted, pace_s=pace_s, timeout=timeout, end=False, checks=checks, look=look)
        await page.evaluate(CLEAR_JS)
        sent = await _now(page)
        if step.action == "goto":
            await page.goto(step.value, wait_until="domcontentloaded")
            events.append(Event(sent, "goto", step.n, step.why, value=step.value))
        elif step.action == "press":
            if step.approved:
                await page.keyboard.press(step.value)
            else:  # risky and refused (a send on Enter): nothing pressed, what it opens may never appear
                pointed = True
            events.append(Event(await _stamp(page, "key", sent), "press", step.n, step.why, value=step.value))
        elif step.action == "scroll":
            await page.mouse.wheel(0, float(step.value or 500))
            events.append(Event(sent, "scroll", step.n, step.why, value=step.value))
        else:
            try:
                loc = await _target(page, step)
            except StepNotFoundError:
                if not pointed or prev is None:
                    raise
                # 2026-12-17 sweep: after "Press it" in the explore, the take only points at the press, so the
                # step it opened ("Yes, delete" in its dialog) is never there: the video ends on the press
                # instead of failing, and Try again can't fail the same way for ever. The steps after it leave
                # the kept steps, so the checks, the script and the film end there too (never "step 2: not
                # checked", a take recorded again and again, then a question about a page still loading)
                steps.end_at(prev.n)
                break
            await loc.scroll_into_view_if_needed()
            await pg.settle(page, 200)
            box = await _box(loc)
            if step.action == "type":
                await loc.click()
                typed = await loc.evaluate(TYPE_IN_PAGE, {"text": step.value, "delay": type_ms})
                events.append(Event(typed["start"] / 1000, "type", step.n, step.why, box, step.value,
                                    end=typed["end"] / 1000))  # fmt: skip
            elif step.action == "select":
                await loc.select_option(label=step.value)
                events.append(Event(sent, "select", step.n, step.why, box, step.value))
            elif step.approved:
                await loc.click()
                events.append(Event(await _stamp(page, "down", sent), "click", step.n, step.why, box))
            else:  # risky and refused: the video points at it, nothing is pressed
                await loc.hover()
                events.append(Event(await _stamp(page, "move", sent), "point", step.n, step.why, box))
                pointed = True
        acted, prev = time.monotonic(), step
    # the result holds on screen, loaded and settled, before the take ends
    await _settled(page, prev, acted, pace_s=pace_s, timeout=timeout, end=True, checks=checks, look=look)
    events.append(Event(await _now(page), "end", 0, "end"))
    return events


CHECKS: Final = "readiness.json"
"""the take's per-step last looks (:func:`perform`'s ``checks``), next to events.json"""


def final_check(walk: Path, steps: Steps) -> list[str]:
    """Before a video is made from the take: every kept step's last moment on screen showed no loading sign
    and its expected content. What failed, in words (empty: the take is good). A take recorded before these
    checks existed has no file and passes."""
    path = walk / CHECKS
    if not path.is_file():
        return []
    try:
        got = {int(c["step"]): c for c in json.loads(path.read_text())}
    except (ValueError, KeyError, TypeError):
        return ["the take's readiness checks can't be read"]
    out: list[str] = []
    for s in steps.kept():
        c = got.get(s.n)
        if c is None:
            out.append(f"step {s.n}: not checked")
            continue
        if c.get("signs"):
            out.append(f"step {s.n} ended while loading: {'; '.join(c['signs'][:2])}")
        if c.get("expect") and c.get("expect_seen") is False:
            out.append(f'step {s.n} ended without "{c["expect"]}" on screen')
    return out


def find_mark(video: Path, *, within_s: float = 120.0, fps: int = 30) -> float | None:
    """Seconds into ``video`` where the magenta sync mark ends (its last frame + one frame)."""
    ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
    raw = subprocess.run(  # noqa: S603
        [ffmpeg, "-v", "error", "-t", str(within_s), "-i", str(video), "-vf", f"fps={fps},scale=4:4",
         "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        capture_output=True, check=True,
    ).stdout  # fmt: skip
    size = 4 * 4 * 3
    seen = False
    for i in range(len(raw) // size):
        px = raw[i * size : (i + 1) * size]
        r, g, b = (sum(px[c::3]) / 16 for c in range(3))
        magenta = r > 200 and g < 60 and b > 200
        if magenta:
            seen = True
        elif seen:
            return i / fps
    return None


def trim(src: Path, out: Path, start_s: float, end_s: float) -> None:
    ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
    subprocess.run(  # noqa: S603
        [ffmpeg, "-y", "-v", "error", "-ss", f"{start_s:.3f}", "-i", str(src), "-t", f"{end_s - start_s:.3f}",
         "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p", "-an", str(out)],
        check=True,
    )  # fmt: skip


async def flash(page: Page) -> tuple[float, float]:
    d: dict[str, Any] = await page.evaluate(FLASH_JS, int(MARK_S * 1000))
    return d["at"] / 1000, d["end"] / 1000


def relative(events: list[Event], mark_end_browser: float, lead_s: float = 0.3) -> list[Event]:
    """Events re-timed from the start of the trimmed take (which starts ``lead_s`` after the mark)."""
    t0 = mark_end_browser + lead_s
    return [
        Event(round(e.t - t0, 3), e.kind, e.step, e.why, e.box, e.value,
              round(e.end - t0, 3) if e.end is not None else None)
        for e in events
    ]  # fmt: skip


def write_events(path: Path, events: list[Event]) -> None:
    path.write_text(json.dumps([asdict(e) for e in events], indent=2, ensure_ascii=False))


def read_events(path: Path) -> list[Event]:
    """The events :func:`write_events` wrote."""
    return [Event(**e) for e in json.loads(path.read_text())]


LEAD_S: Final = 0.3
"""the take starts this long after the sync mark, so no magenta frame survives"""


class TakeError(RuntimeError):
    """The take can't be recorded (no steps, the login expired, no sync mark)."""


async def record(
    page: Page,
    steps: Steps,
    out: Path,
    *,
    say: Callable[[str], None],
    size: tuple[int, int],
    recorder: TakeRecorder | None = None,
    look: StepLook | None = None,
    ready_timeout: float | None = None,
    checks: list[dict[str, Any]] | None = None,
) -> tuple[float, list[Event]]:
    """Replay the kept steps on ``page`` (a fresh session on the saved login, its reference video being
    recorded by the browser provider): the sync mark, then every step at a steady pace. A host's own
    ``recorder`` (:class:`.ports.TakeRecorder`) records it too, from after the login check (the login screens
    are never recorded) to the end; ``look`` is the host's own look at each settled step
    (:data:`.ports.StepLook`). Returns the mark's end on the browser's clock and the events (browser time);
    ``checks`` gets each step's last look (:func:`final_check`). ``size``: the viewport, for the recorder's
    clock. A page not ready within ``ready_timeout`` raises :class:`SlowPageError`. A take that ends on a
    step only pointed at (what came after it never appeared) drops the steps after it from ``steps`` and
    from ``out``/steps.json (:meth:`.steps.Steps.end_at`)."""
    from .login import login_kinds

    kept = steps.kept()
    await pg.laptop_view(page)
    await stamping(page)
    await page.goto(kept[0].url, wait_until="domcontentloaded")
    await pg.settle(page)
    if login_kinds(await page.content(), page.url):
        raise TakeError("the kept login has expired: log in again")
    for name in steps.prep:
        await pg.dismiss_banner(page)
        say(f"PREP: {name}")
    if recorder is not None:  # after the login check: the login screens are never recorded
        await recorder.start(page)
    _mark_at, mark_end = await flash(page)
    say("MARK")
    planned = len(kept)
    events = await perform(page, steps, timeout=ready_timeout, checks=checks, look=look)
    if len(steps.kept()) < planned:  # it ended on a step only pointed at: the folder's steps end there too
        steps.save(out / "steps.json")
        say(f"ENDED AT step {steps.kept()[-1].n}: {planned - len(steps.kept())} later steps never appeared")
    say(f"PERFORMED {len(events) - 1} steps")
    if recorder is not None:  # before the browser is let go (a recorder may fetch with its cookies)
        t0 = (mark_end + LEAD_S) * 1000
        got = await _finish(recorder, t0, events[-1].t * 1000, size)
        say(f"RECORDER {json.dumps(got)}")
    return mark_end, events


async def _finish(rec: TakeRecorder, t0_ms: float, end_ms: float, size: tuple[int, int]) -> dict[str, Any]:
    """The host's recording finished; never fails the take."""
    clock = {"t0_ms": round(t0_ms), "end_ms": round(end_ms), "width": size[0], "height": size[1]}
    try:
        return await rec.finish(clock)
    except Exception as e:
        return {"ok": False, "error": f"{type(e).__name__}"}


def prepare(out: Path, also: tuple[str, ...] = ()) -> None:
    """A take folder ready for a new take: an earlier take's checks never go with this one, nor the host's
    own files of an earlier take (``also``: names in the folder, files or folders)."""
    out.mkdir(parents=True, exist_ok=True)
    for name in also:
        stale = out / name
        if stale.is_dir() and not stale.is_symlink():
            shutil.rmtree(stale)
        elif stale.is_file() or stale.is_symlink():
            stale.unlink()
    (out / CHECKS).unlink(missing_ok=True)


def keep(out: Path, events: list[Event], mark_end: float, checks: list[dict[str, Any]]) -> None:
    """Write the take's events (times from the start of take.mp4, which begins :data:`LEAD_S` after the
    mark) and its readiness checks (the host's own looks, ``"host"``, left out: the host keeps them)."""
    write_events(out / "events.json", relative(events, mark_end, lead_s=LEAD_S))
    plain = [{k: v for k, v in c.items() if k != "host"} for c in checks]
    (out / CHECKS).write_text(json.dumps(plain, indent=2, ensure_ascii=False))


def cut(raw: Path, out: Path) -> dict[str, object]:
    """Find the sync mark in the reference video ``raw`` and trim ``out``/take.mp4 to the steps (events.json's
    length). Returns what it found."""
    events = json.loads((out / "events.json").read_text())
    mark_video = find_mark(raw)
    if mark_video is None:
        raise TakeError("sync mark not found in the recording")
    start = mark_video + LEAD_S
    end = start + float(events[-1]["t"])
    trim(raw, out / "take.mp4", start, end)
    return {"mark_s": round(mark_video, 3), "mark_len_s": MARK_S, "take_s": round(end - start, 2)}
