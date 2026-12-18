"""Script and voice: from the take's steps and stamped events to plan.json, the film's parts and its timed
voice lines (a film renderer turns that into a video).

A walkthrough controls both sides of the sync: we record the take (our browser, our pace) and we write every
line to fit its step's window, so lines are written to the time, rewritten shorter when they still run long,
sped up a little, and when a line still doesn't fit the screen holds while it finishes.

The film: a title, then per chapter a chapter card and the stretch of the take that shows it, then a
closer. Only the stretches with the steps in them are kept: the idle start of the take is cut.

Chapter cards only where they help (not one for every step): the agent's
chapters that stay on the same screen as the one before are one chapter, at most one chapter for every
STEPS_PER_CARD steps (the smallest neighbours joined first), and a film of one chapter has no card at all
(so a video of 3 steps or fewer never has one). See :func:`film_chapters`.

The voice tells the story (what you do and why), never reads the screen, and is timed to the action: each
step's line starts just before the page reacts (the events are stamped inside the page, so this is the
moment the viewer sees it). A line is written to fit the time until the next step. One that still runs over,
in order (:func:`voice`):

1. **rewrite**: a line that would need more than REWRITE_OVER (1.15x) is asked once, of the script's model,
   for a shorter version within its budget, and voiced again (at most one retry a line);
2. **speed**: still over, it is sped up gradually (never slowed, at most 1.25x: :func:`.fit.fit`);
3. **hold**: still over, the take freezes on one frame of the step's window (just before the next step's
   pointer and camera start to move, never before the step's own action has shown) until the line finishes
   and GAP_S has passed; everything after it moves later by the hold, so later lines and the next step's
   click stay together (:attr:`Window.hold_at`, :class:`Part` ``holds``; the film shows the held frame).
"""

from __future__ import annotations

import json
import math
import re
import subprocess
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Final
from urllib.parse import urlsplit

from . import film_time as ft
from . import prompts
from .fit import fit
from .ports import JsonAsk, LlmClient, Prompts, Speech, Tts
from .prompts import OPEN
from .steps import Chapter, Step, Steps

LEAD_S = 0.35
"""a step's line starts this long before its action shows (the voice leads the hand a little)"""
GAP_S = 0.2
"""the shortest quiet between two lines"""
PRE_ROLL_S = 1.0
"""a chapter's stretch of the take starts this long before its first action"""
SECONDS_PER_WORD = 0.4
"""the narrator's measured pace (Chris: 0.36 s a word + stops), rounded up: the word budget's unit"""
CHAPTER_S = 1.4
TITLE_MIN_S = 2.6
CLOSER_MIN_S = 2.4
STEPS_PER_CARD = 3
"""at most one chapter (card) for every this many steps"""
QUIET_DB = -45.0
"""a voice clip's head below this is silence: cut, so the line is heard where it is placed. The level a
finished film's voice is heard at (the host's sync check listens there too): at -50 dB a narrator's noise
floor of about -48 dB was kept as sound, so the words started a third of a second late and the film failed
its sync check (2026-12-18)"""
HEAD_PAD_S = 0.01
"""what is kept of that silence before the first sound"""
REWRITE_OVER = 1.15
"""a step line needing more speed than this to fit is rewritten shorter first (once)"""
HOLD_AFTER_S = 0.6
"""a hold comes at least this long after its step's own action (a typed field: after its last letter)"""
HOLD_BEFORE_S = 1.4
"""and at most this long before the next step's action: a film's pointer (0.35 s lead + up to 1 s of travel)
and camera (1.1 s lead) start moving about then, so the frame held is a still one"""
HOLD_MIN_S = 0.02
"""a line over by less than this is in time (the frame rounding)"""


@dataclass
class Window:
    """Where a step's line may sound, in take seconds."""

    step: int
    at: float
    until: float
    hold_at: float = -1.0
    """where the take holds when this step's line runs long (take seconds; -1: at ``until``)"""

    @property
    def room(self) -> float:
        """the seconds the line may take"""
        return self.until - self.at - GAP_S

    @property
    def words(self) -> int:
        return self.units(SECONDS_PER_WORD)

    def units(self, s_per_unit: float, least: int = 3) -> int:
        """the line's budget in words (characters for a language written without spaces) at a pace of
        ``s_per_unit`` seconds each, at least ``least`` (a line over its room is sped up a little, then the
        take holds while it finishes: :func:`voice`)"""
        return max(least, int(self.room / s_per_unit))

    @property
    def hold(self) -> float:
        return self.until if self.hold_at < 0 else self.hold_at


@dataclass
class Pause:
    """A host's own pause on a step's settled screen (e.g. something shown over it): the take holds ``dur``
    seconds after the step's line; a voice line (``spoken``, ``voice_s`` long, its id ``n<step>``) starts
    ``voice_at`` seconds in. ``data`` goes into the take part's ``notes`` as it is, with the step, its start
    and its length."""

    dur: float
    voice_at: float
    spoken: str
    voice_s: float
    data: dict[str, Any] = field(default_factory=dict)


@dataclass
class Part:
    kind: str  # title | chapter | take | closer
    dur_s: float = 0.0
    n: int = 0
    total: int = 0
    title: str = ""
    start: float = 0.0  # take parts: the stretch of take.mp4
    end: float = 0.0
    headline: str = ""
    subhead: str | None = None
    holds: list[tuple[float, float]] = field(default_factory=list)
    """take parts: (take second, seconds) the take freezes on that frame while a long line finishes"""
    speeds: list[ft.Speed] = field(default_factory=list)
    """take parts: long loading played faster (:mod:`.film_time`)"""
    notes: list[dict[str, Any]] = field(default_factory=list)
    """take parts: a host's own pauses on a step's settled screen (:class:`Pause`; scene seconds)"""

    def as_json(self) -> dict[str, Any]:
        if self.kind == "take":
            out: dict[str, Any] = {"kind": "take", "from": round(self.start, 3), "to": round(self.end, 3)}
            if self.holds:
                out["holds"] = [{"at": round(h, 3), "dur": round(d, 3)} for h, d in self.holds]
            if self.speeds:
                out["speeds"] = [sp.as_json() for sp in self.speeds]
            if self.notes:
                out["notes"] = self.notes
            return out
        if self.kind == "chapter":
            return {
                "kind": "chapter",
                "n": self.n,
                "total": self.total,
                "title": self.title,
                "dur_s": self.dur_s,
            }
        if self.kind == "closer":
            return {"kind": "closer", "headline": self.headline, "subhead": self.subhead, "dur_s": self.dur_s}
        return {"kind": "title", "dur_s": self.dur_s}


@dataclass
class Line:
    id: str
    text: str
    part: int
    at: float  # seconds from the start of its part
    dur: float = 0.0
    audio: str = ""
    speed: float = 1.0
    step: int | None = None


@dataclass
class Script:
    tag: str
    headline: str
    highlight: str | None
    subhead: str | None
    intro: str
    steps: dict[int, str]
    closer_headline: str
    closer_subhead: str | None
    closer: str


@dataclass
class Plan:
    title: dict[str, Any]
    parts: list[Part]
    lines: list[Line]
    checks: dict[str, Any] = field(default_factory=dict)

    def as_json(self) -> dict[str, Any]:
        return {
            "title": self.title,
            "parts": [p.as_json() for p in self.parts],
            "lines": [
                {k: v for k, v in asdict(ln).items() if k not in ("speed",)} | {"speed": ln.speed}
                for ln in self.lines
            ],
            "checks": self.checks,
        }


def _first(events: list[dict[str, Any]], step: int) -> dict[str, Any]:
    return next(e for e in events if e["step"] == step and e["kind"] != "end")


def screen(url: str) -> str:
    """The screen a step is on: its page's host and path (a ``#/route`` counts; a query or an anchor
    doesn't)."""
    u = urlsplit(url.strip())
    route = u.fragment if u.fragment.startswith(("/", "!/")) else ""
    return f"{u.netloc.lower()}{u.path.rstrip('/') or '/'}#{route}"


def film_chapters(steps: Steps) -> list[Chapter]:
    """The film's chapters, from the agent's: one that starts on the screen the one before ended on joins it
    (the card would show nothing new); then, while there are more than one for every STEPS_PER_CARD steps,
    the two neighbours with the fewest steps together are joined (a joined chapter keeps its first title).
    One chapter means no chapter card (:func:`place`)."""
    urls = {s.n: s.url for s in steps.steps}
    out: list[Chapter] = []
    for c in steps.chapters:
        if not c.steps:
            continue
        if out and screen(urls.get(c.steps[0], "")) == screen(urls.get(out[-1].steps[-1], "")):
            out[-1] = Chapter(out[-1].title, [*out[-1].steps, *c.steps])
        else:
            out.append(Chapter(c.title, list(c.steps)))
    most = max(1, sum(len(c.steps) for c in out) // STEPS_PER_CARD)
    while len(out) > most:
        i = min(range(len(out) - 1), key=lambda k: len(out[k].steps) + len(out[k + 1].steps))
        out[i : i + 2] = [Chapter(out[i].title, [*out[i].steps, *out[i + 1].steps])]
    return out


def take_parts(steps: Steps, events: list[dict[str, Any]]) -> list[tuple[str, list[int], float, float]]:
    """(chapter title, its steps, from, to) per film chapter (:func:`film_chapters`): from a moment before its
    first action to where the next chapter's starts (the last: the end of the take). The idle start before
    the first step is cut."""
    end = next(e["t"] for e in events if e["kind"] == "end")
    chapters = film_chapters(steps)
    starts = [max(0.0, _first(events, c.steps[0])["t"] - PRE_ROLL_S) for c in chapters]
    return [
        (c.title, list(c.steps), s, starts[i + 1] if i + 1 < len(starts) else end)
        for i, (c, s) in enumerate(zip(chapters, starts, strict=True))
    ]


def windows(steps: Steps, events: list[dict[str, Any]]) -> list[Window]:
    """Each kept step's time for its line: from just before its action to just before the next step's in
    the same chapter (the chapter's last step: to the end of its stretch of the take). Each window's hold
    point: the still frame before the next step's pointer and camera move (HOLD_BEFORE_S before its action),
    never before this step's own action has shown (HOLD_AFTER_S after it), never past the window."""
    out: list[Window] = []
    for _title, ns, _a, b in take_parts(steps, events):
        firsts = [_first(events, n) for n in ns]
        ats = [max(0.0, e["t"] - LEAD_S) for e in firsts]
        for i, (n, at) in enumerate(zip(ns, ats, strict=True)):
            last = i + 1 == len(ats)
            until = b if last else ats[i + 1]
            e = firsts[i]
            done = float(e.get("end") or e["t"]) + HOLD_AFTER_S
            still = until if last else firsts[i + 1]["t"] - HOLD_BEFORE_S
            out.append(Window(n, at, until, round(min(until, max(done, still)), 3)))
    return out


SCRIPT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "tag",
        "headline",
        "highlight",
        "subhead",
        "intro",
        "steps",
        "closer_headline",
        "closer_subhead",
        "closer",
    ],
    "properties": {
        "tag": {"type": "string"},
        "headline": {"type": "string"},
        "highlight": {"type": "string"},
        "subhead": {"type": "string"},
        "intro": {"type": "string"},
        "steps": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["step", "line"],
                "properties": {"step": {"type": "integer"}, "line": {"type": "string"}},
            },
        },
        "closer_headline": {"type": "string"},
        "closer_subhead": {"type": "string"},
        "closer": {"type": "string"},
    },
}

SYSTEM = prompts.SCRIPT


_STOP = """a an and are as at be by for from in into is it its of on or that the then this to with
    you your yours
    up out off now here there what when where which who will can each new more all any one our their them
    open click press select enter type choose pick go set add use see show button link field box tab menu
    page screen list item option form text input example com www http https"""
STOPWORDS = frozenset(_STOP.split())
"""words that say nothing about which step a line is on (an action verb or a kind of control is shared by
many steps; an example address's ``example.com`` too)"""


def words(text: str) -> set[str]:
    """``text``'s distinctive words: lowercase, possessives and plurals folded, no stopwords or short ones."""
    out = set()
    for w in re.findall(r"[a-zA-Z][a-zA-Z'-]+", text.lower()):
        w = w.removesuffix("'s").strip("'-")
        if len(w) > 4 and w.endswith("s") and not w.endswith("ss"):
            w = w[:-1]
        if len(w) >= 3 and w not in STOPWORDS:
            out.add(w)
    return out


def step_words(step: Step) -> set[str]:
    """What names a step's own action: its target's label and the value it types or picks."""
    return words(f"{step.name} {step.value or ''}")


PLACES: Final = frozenset({"link", "tab", "menuitem"})
"""what a click opens is a place: a later step's line may say where it is ("on the Customers page")"""


def _own(n: int, by_n: dict[int, Step]) -> set[str]:
    """What line ``n`` may name: its step's target and value, and its subject (the step's own ``why``) less
    any later step's target (a why that announces the next step doesn't let the line do it)."""
    s = by_n[n]
    later = set().union(*(step_words(t) for m, t in by_n.items() if m > n))
    return step_words(s) | (words(s.why) - later)


def _crosses(n: int, m: int, by_n: dict[int, Step], own: set[str]) -> set[str]:
    """The words of step ``m`` that line ``n`` may not say: none when ``m`` came before and only opened a
    place (a link, a tab, a menu item) the later step is on."""
    t = by_n[m]
    if m < n and t.action == "click" and t.role in PLACES:
        return set()
    return step_words(t) - own


def crossed(lines: dict[int, str], steps: Steps) -> dict[int, list[int]]:
    """Step lines that repeat or announce another step's action: per line's step, the other steps whose
    target or value it names (a distinctive word of theirs that isn't also its own step's, see
    :func:`_own` and :func:`_crosses`). Empty: every line covers only its own step."""
    by_n = {s.n: s for s in steps.steps}
    out: dict[int, list[int]] = {}
    for n, line in lines.items():
        if n not in by_n:
            continue
        said, own = words(line), _own(n, by_n)
        hits = [m for m in lines if m != n and m in by_n and _crosses(n, m, by_n, own) & said]
        if hits:
            out[n] = hits
    return out


def others_of(n: int, steps: Steps, lines: dict[int, str]) -> list[str]:
    """The other steps' actions a rewrite must never name (an earlier step that only opened the page the
    line is on isn't one: the line may say where it is)."""
    by_n = {s.n: s for s in steps.steps}
    if n not in by_n:
        return []
    own = _own(n, by_n)
    return [
        f"{by_n[m].action} {by_n[m].name!r}"
        for m in lines
        if m != n and m in by_n and _crosses(n, m, by_n, own)
    ]


BARE: Final = {
    "click": "Click here.", "press": "Press the key.", "scroll": "Scroll down.", "goto": "Open the page.",
    "type": "Type it in.", "select": "Pick one.", "hover": "Point here.", "wait": "Wait a moment.",
}  # fmt: skip
"""a step's action with no noun at all: a fallback line that names nothing another step does"""
SAFE: Final = "Then this."
"""stopwords only: a line that can never name another step (the end of every fallback chain)"""


def plain_lines(step: Step, budget: int) -> list[str]:
    """Fallback lines for a step whose line still names another step after its rewrite, plainest first: its
    ``why`` when it fits, the control's name, its action with no noun, and :data:`SAFE`, which can never
    cross, so a walkthrough is never stopped by its script check. Each is within ``budget`` words (never half
    a sentence)."""
    out: list[str] = []
    w = step.why.strip().rstrip(".").split()
    if w and len(w) <= max(3, budget):
        out.append(" ".join(w) + ".")
    if step.name:
        verb = {"type": "Enter", "select": "Choose"}.get(step.action) or (
            "Open" if step.role in PLACES else "Press"
        )
        out.append(f"{verb} {step.name}.")
    out += [BARE.get(step.action, "Do this."), SAFE]
    return list(dict.fromkeys(out))


def plain_line(step: Step, budget: int) -> str:
    """The plainest fallback line (:func:`plain_lines`'s first)."""
    return plain_lines(step, budget)[0]


def brief(steps: Steps, wins: list[Window], least: int = 3) -> str:
    by_n = {s.n: s for s in steps.steps}
    rows = []
    for c in steps.chapters:
        rows.append(f"Chapter: {c.title}")
        for w in (w for w in wins if w.step in c.steps):
            s = by_n[w.step]
            what = f'{s.action} "{s.name}"' + (f' with "{s.value}"' if s.value else "")
            pressed = "" if s.approved else " (NOT PRESSED: only pointed at)"  # a click or a key (Enter)
            budget = w.units(SECONDS_PER_WORD, least)
            rows.append(f"  step {s.n}: {s.why}; {what}{pressed}; budget {budget} words")
    return f"App: {steps.app}\nTask: {steps.task}\n\n" + "\n".join(rows)


def write(steps: Steps, wins: list[Window], llm: LlmClient, model: str = "claude-sonnet-5-5") -> Script:
    return write_priced(steps, wins, llm, model)[0]


def ask_json(
    llm: LlmClient, step: str, version: str, model: str, system: str, user: str, schema: dict[str, Any],
    meta: Any, max_tokens: int = 2000,
) -> tuple[dict[str, Any], float]:  # fmt: skip
    """One structured call of the script's model through the host's client (:class:`.ports.LlmClient`;
    ``meta``: the host's label for the call): the reply's JSON and what it really cost (USD; 0 for a replayed
    or fake call)."""
    return llm.ask_json(JsonAsk(step, version, model, system, user, schema, meta, max_tokens))


def write_priced(
    steps: Steps,
    wins: list[Window],
    llm: LlmClient,
    model: str = "claude-sonnet-5-5",
    meta: Any = None,
    context: str = "",
    prompts: Prompts | None = None,
) -> tuple[Script, float]:
    """The script and what its AI call really cost (USD; 0 for a replayed or fake call). ``meta``: the
    :class:`.ports.JsonAsk` ``meta`` the host labels the call with. ``context``: the host's notes on the
    product, read as data for names and words; ``prompts``: the host's prompts
    (:mod:`.prompts`)."""
    d, usd = ask_json(
        llm,
        "walkthrough-script",
        "walkthrough-script.v4",
        model,
        (prompts or OPEN).get("script.system"),
        brief(steps, wins) + (f"\n\n{context}" if context else ""),
        SCRIPT_SCHEMA,
        meta,
    )
    got = [int(x["step"]) for x in d["steps"]]
    if sorted(got) != sorted(w.step for w in wins):  # each line returned with the step it covers
        raise ValueError(f"the script's lines cover steps {got}, not {[w.step for w in wins]}")
    script = Script(
        tag=d["tag"], headline=d["headline"], highlight=d["highlight"] or None, subhead=d["subhead"] or None,
        intro=d["intro"], steps={int(x["step"]): x["line"] for x in d["steps"]},
        closer_headline=d["closer_headline"], closer_subhead=d["closer_subhead"] or None, closer=d["closer"],
    )  # fmt: skip
    return script, usd


REWRITE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["line"],
    "properties": {"line": {"type": "string"}},
}
REWRITE_SYSTEM = prompts.REWRITE


def rewrite_line(
    text: str,
    budget: int,
    unit: str,
    context: str,
    llm: LlmClient,
    model: str = "claude-sonnet-5-5",
    meta: Any = None,
    avoid: list[str] | None = None,
    prompts: Prompts | None = None,
) -> tuple[str, float]:
    """A shorter ``text`` within ``budget`` ``unit``s (words or characters) that covers only its own step
    (``avoid``: the other steps' actions, never named), from the script's model: one structured call. Returns
    the line (``text`` itself when the reply is empty) and what it cost."""
    user = json.dumps(
        {
            "line": text,
            "budget": budget,
            "unit": unit,
            "step": context[:400],
            "never_mention": (avoid or [])[:30],
        },
        ensure_ascii=False,
    )
    d, usd = ask_json(
        llm, "walkthrough-rewrite", "walkthrough-rewrite.v2", model, (prompts or OPEN).get("script.rewrite"),
        user, REWRITE_SCHEMA, meta, max_tokens=400,
    )  # fmt: skip
    line = str(d.get("line") or "").strip()[:600]
    return (line or text), usd


def length_s(path: Path) -> float:
    out = subprocess.run(  # noqa: S603
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],  # noqa: S607
        capture_output=True, text=True, check=True,
    ).stdout  # fmt: skip
    return float(out.strip())


def head_silence(path: Path) -> float:
    """Seconds of silence (under QUIET_DB) before the first sound of an audio file."""
    err = subprocess.run(  # noqa: S603
        ["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-af",  # noqa: S607
         f"silencedetect=n={QUIET_DB}dB:d=0.005", "-f", "null", "-"],
        capture_output=True, text=True, check=True,
    ).stderr  # fmt: skip
    starts = [float(x.split()[0]) for x in err.split("silence_start: ")[1:]]
    ends = [float(x.split()[0]) for x in err.split("silence_end: ")[1:]]
    if not starts or starts[0] > 0.01:
        return 0.0
    return ends[0] if ends else length_s(path)


def trim_head(src: Path, dst: Path) -> None:
    """``src`` as mp3 into ``dst`` without the silence at its head (HEAD_PAD_S of it kept): a voice clip's
    first sound is then where its line is placed. The narrator's clips start with anything from none to a
    third of a second of silence (a closer was heard 0.35 s late, 2026-12-06)."""
    subprocess.run(  # noqa: S603
        ["ffmpeg", "-y", "-v", "error", "-i", str(src), "-af",  # noqa: S607
         f"silenceremove=start_periods=1:start_threshold={QUIET_DB}dB:start_silence={HEAD_PAD_S}"
         ":detection=peak",
         "-c:a", "libmp3lame", "-q:a", "2", str(dst)],
        check=True,
    )  # fmt: skip


def place(
    script: Script,
    steps: Steps,
    events: list[dict[str, Any]],
    lengths: dict[str, float],
    holds: dict[str, float] | None = None,
    moment: tuple[float, float] = (0.0, 0.0),
    loads: dict[int, tuple[float, float]] | None = None,
    pauses: dict[int, Pause] | None = None,
) -> Plan:
    """The film's parts and each line's place in them. ``lengths``: each line's spoken seconds (after
    fitting); ``holds``: how long the take holds for a step line that still runs long (:func:`voice`);
    ``moment``: the seconds the title and the closer need at least on top of their shortest for the logo
    moment (a host whose title and closer play an animated mark). A
    step line sits at its action, in the take part that holds it; each hold is at its window's hold point
    and moves everything after it in the part later by its length. ``loads``: each step's loading (action,
    result settled; take seconds, :func:`.film_time.loads_of`): long loading plays faster and the part ends
    a moment after its last line and result (:func:`.film_time.squeeze`). ``pauses``: a host's own pause on a
    step's settled screen (:class:`Pause`): the take holds there while it plays."""
    holds = holds or {}
    wins = {w.step: w for w in windows(steps, events)}
    parts: list[Part] = [
        Part("title", dur_s=round(max(TITLE_MIN_S + moment[0], lengths.get("intro", 0) + 1.0), 2))
    ]
    lines = [Line("intro", script.intro, 0, 0.5, lengths.get("intro", 0))]
    chapters = take_parts(steps, events)
    for i, (title, ns, a, b) in enumerate(chapters):
        if len(chapters) > 1:  # a film of one chapter has no card
            parts.append(Part("chapter", dur_s=CHAPTER_S, n=i + 1, total=len(chapters), title=title))
        take = Part("take", start=a, end=b)
        parts.append(take)
        for n in ns:  # a step line that still runs long: the take holds while it finishes
            lid = f"s{n}"
            if n in script.steps and holds.get(lid, 0.0) > 0:
                take.holds.append((wins[n].hold, round(holds[lid], 3)))
        if loads:
            said = [(wins[n].at, lengths.get(f"s{n}", 0)) for n in ns if n in script.steps]
            take.speeds, take.end = ft.squeeze(a, b, [loads[n] for n in ns if n in loads], said, take.holds)
            take.holds = [(h, d) for h, d in take.holds if h < take.end]  # past the new end: not needed
        # a host's pause: the take holds on the step's settled screen (after its line's own hold there)
        noted: list[tuple[int, float, Pause]] = []
        for n in ns:
            if pauses and n in pauses and n in script.steps:
                noted.append((n, round(min(wins[n].hold, take.end), 3), pauses[n]))
        line_holds = list(take.holds)
        take.holds = sorted(line_holds + [(h, p.dur) for _n, h, p in noted], key=lambda x: x[0])
        for n in ns:
            if n in script.steps:
                lid = f"s{n}"
                at = round(ft.scene_at(wins[n].at, a, take.holds, take.speeds), 3)
                lines.append(Line(lid, script.steps[n], len(parts) - 1, at, lengths.get(lid, 0), step=n))
        for n, h, p in noted:
            own = sum(d for x, d in line_holds if abs(x - h) < 1e-6)
            start = round(ft.scene_at(h, a, take.holds, take.speeds) + own, 3)
            lines.append(Line(f"n{n}", p.spoken, len(parts) - 1, round(start + p.voice_at, 3), p.voice_s))
            take.notes.append({"step": n, "start": start, "dur": p.dur, **p.data})
        # the part's last line still speaking at its end: the take holds on its last frame until it's done
        mine = [ln for ln in lines if ln.part == len(parts) - 1]
        if mine:
            past = max(ln.at + ln.dur for ln in mine) - part_len(take)
            if past > 1e-3:
                take.holds.append((take.end, round(past + END_PAD_S, 3)))
    lines.sort(key=lambda ln: (ln.part, ln.at))
    closer_dur = round(max(CLOSER_MIN_S + moment[1], lengths.get("closer", 0) + 1.0), 2)
    parts.append(
        Part("closer", dur_s=closer_dur, headline=script.closer_headline, subhead=script.closer_subhead)
    )
    lines.append(Line("closer", script.closer, len(parts) - 1, 0.3, lengths.get("closer", 0)))
    heading: dict[str, Any] = {
        "tag": script.tag,
        "headline": script.headline,
        "highlight": script.highlight,
        "subhead": script.subhead,
    }
    return Plan(heading, parts, lines, checks=check(parts, lines))


END_PAD_S: Final = 0.2
"""the take holds this much past a last line that would run over its part's end"""


def part_len(p: Part) -> float:
    return ft.part_length(p.start, p.end, p.holds, p.speeds) if p.kind == "take" else p.dur_s


def check(parts: list[Part], lines: list[Line]) -> dict[str, Any]:
    """Lines that run into the next line or past their part's end (the voice would fall behind the
    picture): must be empty before a video is made."""
    over = []
    for i, ln in enumerate(lines):
        end = ln.at + ln.dur
        nxt = lines[i + 1] if i + 1 < len(lines) and lines[i + 1].part == ln.part else None
        limit = nxt.at - GAP_S if nxt else part_len(parts[ln.part])
        if end > limit + 1e-3:
            over.append({"line": ln.id, "over_s": round(end - limit, 2)})
    return {"overruns": over}


@dataclass
class Voiced:
    """What :func:`voice` made: per line id its spoken seconds (as placed), speed, hold (seconds the take
    holds for it; only step lines), text (a rewritten line's new words) and its seconds at normal speed;
    what the voice and the rewrites cost."""

    lengths: dict[str, float]
    speeds: dict[str, float]
    holds: dict[str, float]
    texts: dict[str, str]
    plain: dict[str, float]
    tts_usd: float = 0.0
    rewrite_usd: float = 0.0
    rewritten: list[str] = field(default_factory=list)


Rewriter = Any
"""``rewrite(line_id, text, budget) -> (shorter text, usd) | None``: a line's one rewrite (:func:`voice`)"""


def voice(
    script: Script,
    wins: list[Window],
    tts: Tts,
    narrator: Any,
    out: Path,
    *,
    lang: str = "en",
    s_per_unit: float = SECONDS_PER_WORD,
    rewrite: Rewriter | None = None,
    env: Mapping[str, str] | None = None,
) -> Voiced:
    """Record every line into ``out``/vo (mp3, the silence at its head cut) and fit each step line into its
    window: a line needing more than REWRITE_OVER is rewritten shorter once (``rewrite``) and recorded
    again; one still too long is sped up gradually (never slowed, at most 1.25x); one still too long holds
    the take (:attr:`Voiced.holds`). ``lang``: the script's language (the voice is told it); ``s_per_unit``:
    the narrator's pace in it, for a rewrite's budget; ``narrator``: its ``voice_id`` and ``model``; ``env``:
    the environment ffmpeg runs with when a line is sped up."""

    vo = out / "vo"
    vo.mkdir(parents=True, exist_ok=True)
    wins_by = {f"s{w.step}": w for w in wins}
    room = {lid: w.room for lid, w in wins_by.items()}
    texts = (
        {"intro": script.intro} | {f"s{n}": t for n, t in script.steps.items()} | {"closer": script.closer}
    )
    ids = list(texts)
    done = Voiced({}, {}, {}, {}, {})
    usd = 0.0

    def record(i: int, lid: str) -> tuple[Path, float]:
        nonlocal usd
        clip = tts.say(
            Speech(
                text=texts[lid], voice=narrator.voice_id, model=narrator.model,
                previous=texts[ids[i - 1]] if i else None,
                next=texts[ids[i + 1]] if i + 1 < len(ids) else None,
                language=lang if lang != "en" else None,  # English: none, so its clips stay the same
            )
        )  # fmt: skip
        usd += clip.usd
        raw = vo / f"{lid}.raw.{clip.ext}"
        raw.write_bytes(clip.audio)
        head = vo / f"{lid}.head.mp3"
        trim_head(raw, head)  # the line's first sound at its place
        return head, length_s(head)

    for i, lid in enumerate(ids):
        head, total = record(i, lid)
        if lid in room and rewrite is not None and total > room[lid] * REWRITE_OVER:
            budget = wins_by[lid].units(s_per_unit)
            got = rewrite(lid, texts[lid], budget)
            if got is not None:
                new, cost = got
                done.rewrite_usd += cost
                if new.strip() and new.strip() != texts[lid]:
                    texts[lid] = new.strip()
                    done.rewritten.append(lid)
                    head, total = record(i, lid)
        dst = vo / f"{lid}.mp3"
        if lid in room and total > room[lid]:
            done.speeds[lid], _ = fit(head, dst, room[lid], total, env)
            head.unlink()
        else:
            head.replace(dst)
            done.speeds[lid] = 1.0
        done.lengths[lid] = round(length_s(dst), 3)
        done.plain[lid] = round(total, 3)
        over = done.lengths[lid] - room[lid] if lid in room else 0.0
        if over > HOLD_MIN_S:
            done.holds[lid] = math.ceil(over * 100) / 100
    done.texts = texts
    done.tts_usd = round(usd, 4)
    return done
