"""The take folder: one run's files, the data contract between the core and a host (a host may read it and
add files of its own beside these). The names below are the format; :data:`FORMAT` goes up when a name or a
file's shape changes in a way an older reader can't follow."""

from __future__ import annotations

from typing import Final

from . import events, take

FORMAT: Final = 1
STEPS: Final = "steps.json"
"""the steps the explore pass found (:class:`.steps.Steps`)"""
STILLS: Final = "stills"
"""a picture after each step, ``NN.jpg``"""
AGENT: Final = "agent"
"""the explore agent's conversation (one JSONL per conversation), to carry it on"""
EVENTS: Final = "events.json"
"""the take's stamped events (clicks, typing, boxes; seconds from the start of ``take.mp4``)"""
CHECKS: Final = take.CHECKS
"""each step's last look in the take (readiness)"""
REFERENCE: Final = "recording.mp4"
"""the browser provider's own recording of the take, untrimmed"""
TAKE: Final = "take.mp4"
"""the reference recording trimmed to the steps"""
SCRIPT: Final = "script.json"
"""the narration, written to the take's timing (:class:`.script.Script`)"""
VOICE: Final = "vo"
"""each line's audio, ``<line id>.mp3``"""
PLAN: Final = "plan.json"
"""the film's plan: parts, lines, holds (:func:`.script.place`)"""
PERSON: Final = events.FILE
"""everything the person was told and asked, and their answers (:mod:`.events`)"""
NAMES: Final = (STEPS, STILLS, AGENT, EVENTS, CHECKS, REFERENCE, TAKE, SCRIPT, VOICE, PLAN, PERSON)
