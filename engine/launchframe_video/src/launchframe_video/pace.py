"""How long the narrator takes to say a line, per voice: seconds per word plus a pause per sentence break.

One number of words a second was wrong both ways: a line of short sentences ("Checkout breaks. Docs are
wrong.") takes far longer than its words suggest, since every full stop is a pause and the words around it
are stressed. Each voice is measured on lines it read at normal speed and fitted to
``seconds = words * word_s + (sentences - 1) * stop_s``. A voice not measured yet keeps the old 2.6 words
a second (no stop cost), so nothing changes for it until it is.

The story writer and the video agent both plan with the pace of the voice that will read the video, so a
line is written for the time its scene has (the user's call, 2026-11-29: plan the voice to the screen, never
slow it down; a pause of up to :data:`MAX_PAUSE_S` between lines is fine under music)."""

from __future__ import annotations

import math
import re
import time
from collections.abc import Callable
from typing import Final, NamedTuple


class Pace(NamedTuple):
    word_s: float
    """seconds per word"""
    stop_s: float
    """seconds each sentence break adds"""
    measured: str = ""
    """when and on what it was measured ("" for the stand-in)"""


DEFAULT: Final = Pace(1 / 2.6, 0.0)
PACES: Final[dict[str, Pace]] = {
    # best fit of 15 takes of 5 Postman lines (2026-11-29): 0.44 s off on average. The same words vary
    # by up to 1.2 s between takes, so no formula is exact: the recorded line decides (fit_voice)
    "aura-2-thalia-en": Pace(0.28, 0.73, "2026-11-29, 15 takes of 5 lines"),
    "george": Pace(0.336, 0.370, "2026-12-01, 20 takes of 10 lines"),  # through OpenRouter, 0.25 s off
    "aura-2-mars-en": Pace(0.314, 0.497, "2026-12-01, 30 takes of 10 lines"),  # 0.36 s off on average
    # Eleven v4 Turbo via OpenRouter, 0.56 s off
    "chris": Pace(0.360, 0.160, "2026-12-05, 20 takes of 10 lines"),
}

AIR_S: Final = 0.3
"""the breath kept after a line before its scene's cut"""
MAX_PAUSE_S: Final = 2.0
"""the longest quiet after a line before the cut (music plays under it); more sounds like a mistake"""
MAX_SPEED: Final = 1.25
"""the fastest the later sentences of a long line are read when it must finish in its scene"""

_STOP = re.compile(r"[.!?…]+(?=\s|$)")


def sentences(text: str) -> int:
    return max(1, len(_STOP.findall(text.strip())))


def seconds(text: str, pace: Pace = DEFAULT) -> float:
    """About how long ``text`` takes to say at normal speed."""
    words = len(text.split())
    if not words:
        return 0.0
    return words * pace.word_s + (sentences(text) - 1) * pace.stop_s


def room(scene_s: float) -> float:
    """The speaking time a scene of ``scene_s`` seconds has (its breath kept)."""
    return max(0.0, scene_s - AIR_S)


def fits(text: str, scene_s: float, pace: Pace = DEFAULT) -> bool:
    return seconds(text, pace) <= room(scene_s) + max(0.05, pace.word_s / 2)


def thin(text: str, scene_s: float, pace: Pace = DEFAULT) -> bool:
    """The line leaves more than :data:`MAX_PAUSE_S` of quiet (never for an unmeasured voice)."""
    return bool(pace.measured and text.strip()) and room(scene_s) - seconds(text, pace) > MAX_PAUSE_S


def budget(scene_s: float, pace: Pace = DEFAULT, words_per_sentence: float = 8.0) -> int:
    """About how many words fit a scene, for lines of about ``words_per_sentence`` words a sentence."""
    per_word = pace.word_s + pace.stop_s / words_per_sentence
    words = (room(scene_s) + pace.stop_s) / per_word
    return max(1, math.floor(words + (0.5 if pace.stop_s == 0 else 0.0)))  # stand-in: rounded, as before


def for_voice(voice: str | None) -> Pace:
    return PACES.get(voice or "", DEFAULT)


_source: Callable[[], str | None] | None = None
_cached: tuple[float, Pace] | None = None


def use(source: Callable[[], str | None] | None) -> None:
    """Where this process finds the narrator's voice. Set by the server and by each video job; without
    one (tests, the free edition) lines are planned with the stand-in, never with a database read."""
    global _source, _cached
    _source, _cached = source, None


def current() -> Pace:
    """The pace of the voice that reads the video (looked up at most every 30 s)."""
    global _cached
    if _source is None:
        return DEFAULT
    now = time.monotonic()
    if _cached is None or now - _cached[0] >= 30:
        _cached = (now, for_voice(_source()))
    return _cached[1]


def describe(pace: Pace) -> str:
    """The pace in words for the writer and the agent."""
    if pace.stop_s <= 0:
        return f"about {1 / pace.word_s:.1f} words a second"
    return (
        f"about {pace.word_s:.2f} s a word, plus {pace.stop_s:.2f} s for every full stop (a line of short "
        "sentences takes far longer than its words suggest)"
    )


def vo_line(p: Pace) -> str:
    """The story's vo field description at pace ``p``: so each line is written for its scene's time."""
    return (
        "the voice-over line, written to be spoken (full sentences, numbers as said aloud), and written for "
        f"its scene's length: the narrator reads at {describe(p)}; a line must be said within the "
        f"scene less {AIR_S:g} s, and should leave no more than {MAX_PAUSE_S:g} s of it quiet "
        f"(about {budget(8, p)} words for 8 s, {budget(5, p)} for 5 s, in sentences of about 8 "
        "words; fewer if the sentences are short)"
    )
