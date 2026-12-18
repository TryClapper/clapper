"""Fit a voice line into the time it has, without ever slowing it down.

A line recorded at normal speed that runs past its time is sped up gradually: it is cut at its own pauses
(between sentences and phrases), the first part stays at normal speed and each later part is a little
faster, up to :data:`MAX_SPEED`, so the speed-up is heard as the narrator picking up pace toward the end,
never as a jump. A line with no pause in it is sped up evenly, by as little as fits. ffmpeg's atempo keeps
the pitch. A line shorter than its time is left as it is.

``env``: the environment ffmpeg runs with (None: this process's)."""

from __future__ import annotations

import re
import subprocess
from collections.abc import Mapping
from itertools import pairwise
from pathlib import Path
from typing import Final

MAX_SPEED: Final = 1.25
"""the fastest a line is ever read"""
PAUSE_DB = -35
PAUSE_MIN_S = 0.12


def pauses(path: Path, env: Mapping[str, str] | None = None) -> list[tuple[float, float]]:
    """The quiet stretches inside the line (not at its ends), as (start, end) seconds."""
    find = f"silencedetect=noise={PAUSE_DB}dB:d={PAUSE_MIN_S}"
    err = subprocess.run(  # noqa: S603  (fixed arguments, no shell)
        ["ffmpeg", "-hide_banner", "-i", str(path), "-af", find, "-f", "null", "-"],  # noqa: S607
        capture_output=True, text=True, check=False, env=env,
    ).stderr  # fmt: skip
    starts = [float(x) for x in re.findall(r"silence_start: ([\d.]+)", err)]
    ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", err)]
    return [(a, b) for a, b in zip(starts, ends, strict=False) if a > 0.05]


def plan(lengths: list[float], target: float, cap: float = MAX_SPEED) -> list[float]:
    """Speeds for the line's parts (in order) so it lasts about ``target`` seconds: all 1.0 when it already
    fits; one part: evenly, as little as fits; more: the first at 1.0 and each later one faster, rising
    evenly to the last, which is never above ``cap``. When even that is too long, the fastest ramp allowed."""
    n = len(lengths)
    if not n or sum(lengths) <= target:
        return [1.0] * n
    if n == 1:
        return [min(cap, lengths[0] / target)]

    def ramp(top: float) -> list[float]:
        return [1.0 + (top - 1.0) * i / (n - 1) for i in range(n)]

    def lasts(top: float) -> float:
        return sum(x / s for x, s in zip(lengths, ramp(top), strict=True))

    if lasts(cap) >= target:
        return ramp(cap)
    lo, hi = 1.0, cap
    for _ in range(40):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if lasts(mid) > target else (lo, mid)
    return ramp(hi)


def parts(total: float, gaps: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """The line cut in the middle of each inner pause."""
    cuts = [0.0, *((a + b) / 2 for a, b in gaps if b < total - 0.05), total]
    return list(pairwise(cuts))


def fit(
    src: Path, dst: Path, target: float, total: float, env: Mapping[str, str] | None = None
) -> tuple[float, float]:
    """Write ``src`` (``total`` s long) to ``dst`` fitted to ``target`` s. Returns the top speed used
    (1.0: copied as it is) and the expected new length."""
    pieces = parts(total, pauses(src, env))
    speeds = plan([b - a for a, b in pieces], target)
    if max(speeds) <= 1.0 + 1e-3:
        dst.write_bytes(src.read_bytes())
        return 1.0, total
    chains = [
        f"[0:a]atrim=start={a:.3f}:end={b:.3f},asetpts=PTS-STARTPTS,atempo={s:.4f}[p{i}]"
        for i, ((a, b), s) in enumerate(zip(pieces, speeds, strict=True))
    ]
    graph = ";".join(chains) + ";" + "".join(f"[p{i}]" for i in range(len(pieces)))
    graph += f"concat=n={len(pieces)}:v=0:a=1[out]"
    subprocess.run(  # noqa: S603  (fixed arguments, no shell)
        ["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-filter_complex", graph,  # noqa: S607
         "-map", "[out]", "-c:a", "libmp3lame", "-q:a", "2", str(dst)],
        check=True, env=env,
    )  # fmt: skip
    new = sum((b - a) / s for (a, b), s in zip(pieces, speeds, strict=True))
    return max(speeds), new
