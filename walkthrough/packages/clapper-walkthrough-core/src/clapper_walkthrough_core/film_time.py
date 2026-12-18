"""The take's time in the film: the take is recorded in full (every readiness wait), and the film shortens
long loading the way a viewer wants to see it.

* A loading stretch (after an action, before its result is on screen) longer than :data:`MAX_LOAD_S` plays
  faster (``speeds``: take seconds ``[from, to)`` at ``rate``x), so it lasts about :data:`TARGET_LOAD_S`; it
  keeps moving (never a frozen frame), and the moment the result appears plays at normal speed.
* The take part ends :data:`TAIL_S` after the later of its last line and its last result (never before the
  result has been on screen :data:`RESULT_HOLD_S`), so no long silent tail is left.
* ``holds`` (a long line finishing on a frozen frame) stay as they were; holds and speeds make one map between
  take seconds and the scene's own seconds (:func:`scene_at`, :func:`take_at`).
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any, Final

MAX_LOAD_S: Final = 1.5
"""a loading stretch longer than this is shortened"""
TARGET_LOAD_S: Final = 1.0
"""what a shortened loading stretch lasts in the film"""
MAX_RATE: Final = 12.0
"""the fastest a loading stretch plays"""
LONGEST_LOAD_S: Final = 2.0
"""the longest a shortened loading stretch plays: a wait that would still run longer at MAX_RATE plays as fast
as it must to fit (a page frozen for 90 s was 7 s of a silent "Generating..." at 12x, and the film was
refused for dead air, 2026-12-18), up to TOP_RATE"""
TOP_RATE: Final = 100.0
"""the fastest any stretch plays: the film kit's own limit (wt-holds.ts WT_MAX_RATE), past which it drops the
stretch"""
KEEP_AFTER_ACTION_S: Final = 0.6
"""the action and its first reaction play at normal speed"""
KEEP_BEFORE_RESULT_S: Final = 0.4
"""the result appearing plays at normal speed"""
RESULT_HOLD_S: Final = 1.6
"""the settled result stays on screen at least this long"""
TAIL_S: Final = 1.5
"""after the last line and the last result, the take part ends this much later"""
QUIET_MAX_S: Final = 1.9
"""the most the take part runs on after its last line: the film kit refuses more than 2 s with no voice (its
DEAD AIR check), so loading before a result plays faster still until the held result fits"""


@dataclass(frozen=True)
class Speed:
    start: float
    end: float
    rate: float

    def as_json(self) -> dict[str, float]:
        return {"from": round(self.start, 3), "to": round(self.end, 3), "rate": round(self.rate, 3)}


def scene_at(
    t: float, a: float, holds: Iterable[tuple[float, float]] = (), speeds: Iterable[Speed] = ()
) -> float:
    """Seconds into the scene (a take part from take second ``a``) where take second ``t`` first shows: the
    take runs, faster through each speed stretch, and every hold before ``t`` comes first."""
    s = t - a
    for sp in speeds:
        lo, hi = max(a, sp.start), min(t, sp.end)
        if hi > lo:
            s -= (hi - lo) * (1 - 1 / sp.rate)
    return s + sum(d for h, d in holds if h < t)


def take_at(
    s: float, a: float, b: float, holds: Sequence[tuple[float, float]] = (), speeds: Sequence[Speed] = ()
) -> float:
    """The take second the scene shows at its second ``s`` (inside a hold: the held moment)."""
    lo, hi = a, b
    if scene_at(hi, a, holds, speeds) <= s:
        return b
    for _ in range(60):  # the map never goes back: halve to a microsecond
        mid = (lo + hi) / 2
        if scene_at(mid, a, holds, speeds) < s:
            lo = mid
        else:
            hi = mid
    return round(lo, 4)


def part_length(
    a: float, b: float, holds: Sequence[tuple[float, float]] = (), speeds: Sequence[Speed] = ()
) -> float:
    return scene_at(b, a, holds, speeds) + sum(d for h, d in holds if h >= b)


def loads_of(
    checks: list[dict[str, Any]], events: list[dict[str, Any]], quiet_s: float
) -> dict[int, tuple[float, float]]:
    """Each step's loading (take seconds): from its action until its result settled, as the take's readiness
    checks say (``waited_s`` after the action; a ``quiet`` settle had nothing change for ``quiet_s`` before
    it was accepted, so the result was there that much earlier)."""
    out: dict[int, tuple[float, float]] = {}
    for c in checks:
        try:
            n, waited = int(c["step"]), float(c.get("waited_s") or 0)
        except (KeyError, TypeError, ValueError):
            continue
        acted = next((float(e["t"]) for e in events if e.get("step") == n and e.get("kind") != "end"), None)
        if acted is None or waited <= 0:
            continue
        end = float(
            next((e.get("end") for e in events if e.get("step") == n and e.get("end")), acted) or acted
        )
        ready = end + waited - (quiet_s if c.get("settled", "quiet") == "quiet" else 0.0)
        out[n] = (end, max(end, ready))
    return out


def squeeze(
    a: float,
    b: float,
    loads: Iterable[tuple[float, float]],
    lines: Iterable[tuple[float, float]],
    holds: Sequence[tuple[float, float]] = (),
) -> tuple[list[Speed], float]:
    """The speed stretches and the new end of a take part ``[a, b]``: ``loads`` (action, result settled) in
    take seconds; ``lines`` (take second the line starts, its seconds). Loading longer than
    :data:`MAX_LOAD_S` plays faster; the part ends :data:`TAIL_S` after its last line and its last result.
    A part that would end before its lines do keeps more of its loading at normal speed."""
    loads = [(x, y) for x, y in loads if a <= x < b]
    lines = list(lines)
    speeds: list[Speed] = []
    for acted, ready in loads:
        lo, hi = acted + KEEP_AFTER_ACTION_S, min(b, ready - KEEP_BEFORE_RESULT_S)
        if hi - lo > MAX_LOAD_S:
            rate = min(MAX_RATE, (hi - lo) / TARGET_LOAD_S)
            speeds.append(Speed(lo, hi, min(TOP_RATE, max(rate, (hi - lo) / LONGEST_LOAD_S))))
    speeds.sort(key=lambda s: s.start)

    def ends(sp: Sequence[Speed]) -> float:
        return max((scene_at(t, a, holds, sp) + d for t, d in lines), default=0.0)

    for _ in range(12):  # the lines need the time: slow the stretches down until they fit
        line_end = ends(speeds)
        result = max((r for _x, r in loads), default=a)
        want = max(line_end + TAIL_S, scene_at(min(b, result), a, holds, speeds) + RESULT_HOLD_S)
        if want <= part_length(a, b, holds, speeds) + 1e-6 or not speeds:
            break
        speeds = [Speed(s.start, s.end, max(1.0, s.rate * 0.7)) for s in speeds]
        speeds = [s for s in speeds if s.rate > 1.05]
    result = max((r for _x, r in loads), default=a)
    for _ in range(24):  # no more than QUIET_MAX_S with no voice: the loading plays faster still
        if scene_at(min(b, result), a, holds, speeds) + RESULT_HOLD_S <= ends(speeds) + QUIET_MAX_S:
            break
        faster = [Speed(s.start, s.end, min(TOP_RATE, s.rate * 1.25)) for s in speeds]
        if faster == speeds:
            break
        speeds = faster
    line_end = ends(speeds)
    want = max(line_end + TAIL_S, scene_at(min(b, result), a, holds, speeds) + RESULT_HOLD_S)
    end = take_at(want, a, b, holds, speeds) if loads else b
    end = round(min(b, max(end, a + 0.1)), 3)
    speeds = [Speed(s.start, min(s.end, end), s.rate) for s in speeds if s.start < end]
    return speeds, end
