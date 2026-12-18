"""The plug-in points: everything the core uses but doesn't own, as small protocols, carried by one
:class:`Runtime` the host builds (explicit injection, no discovery).

| Port | What it does |
|---|---|
| :class:`BrowserProvider` | a browser session (log in, explore, take), its live view, its reference video |
| :class:`.events.Channel` + listeners | what the person sees and answers (:mod:`.events`) |
| :class:`AgentRunner` | runs the explore agent over the core's browser tools (:mod:`.explore`) |
| :class:`LlmClient` | one structured model call (the script, a shorter line, "inside the app or not") |
| :class:`Prompts` | the prompts by name (:mod:`.prompts` holds the open defaults) |
| :class:`Tts` | a narration line as audio |
| :class:`Storage` | where a run's take folder lives, and when it is final |
| :class:`FilmRenderer` | the finished film from the plan, the take and the voice |
| :class:`Meter` | what each model, voice and browser call cost |
| :class:`TakeRecorder` | a host's own recording of the take, beside the reference video |
| :data:`StepLook` | a host's own look at each settled step of the take, kept with its check |
| :class:`.config.Config` | plain settings |
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any, Literal, Protocol, runtime_checkable

from .config import Config

Purpose = Literal["login", "explore", "take"]


@runtime_checkable
class BrowserSession(Protocol):
    id: str
    connect_url: str


@runtime_checkable
class BrowserProvider(Protocol):
    async def open(self, *, purpose: Purpose, profile: str, record: bool) -> BrowserSession:
        """A browser on the saved login ``profile``; ``record``: the provider records a reference video."""
        ...

    async def connect(self, session: BrowserSession) -> tuple[Any, Any, Any]:
        """``(playwright, browser, page)`` over CDP, the page at the take's size."""
        ...

    async def live_view_url(self, session_id: str) -> str: ...

    async def reference_video(self, session_id: str, dest: Path) -> Path:
        """The provider's own recording of a ``record`` session, written to ``dest``."""
        ...

    async def release(self, session_id: str) -> None: ...

    async def aclose(self) -> None: ...


@dataclass
class AgentTurn:
    """What one run of the agent did: its conversation (to carry on), what it cost, how long it took."""

    session_id: str = ""
    cost_usd: float = 0.0
    turns: int = 0
    log: list[str] = field(default_factory=list)
    spoke: bool = False
    """the agent said or did anything (a run that failed before it did can start a new conversation)"""


@runtime_checkable
class AgentRunner(Protocol):
    async def run(
        self,
        tools: list[Any],
        message: str,
        *,
        system: str,
        model: str,
        max_turns: int,
        cwd: Path,
        resume: str,
        blocked: Callable[[], str | None],
        on_session: Callable[[str], None],
        on_line: Callable[[str], None],
        into: AgentTurn | None = None,
    ) -> AgentTurn:
        """Run the agent on ``message`` with only ``tools`` (:class:`.explore.Tool`; nothing else: no shell,
        no files, no web) until it ends its turn. ``resume``: the conversation to carry on (empty: a new
        one); ``blocked()``: a reason every tool call is refused right now (the run waits on the person);
        ``on_session``: the conversation's id as soon as it exists; ``on_line``: a readable line per step;
        ``into``: filled as the run goes (kept when it fails)."""
        ...

    def can_resume(self, cwd: Path, session_id: str) -> bool:
        """The conversation ``session_id`` (kept under ``cwd``) can be carried on."""
        ...


@dataclass
class JsonAsk:
    """One structured model call: the reply is JSON matching ``schema``."""

    step: str
    version: str
    model: str
    system: str
    user: str
    schema: dict[str, Any]
    meta: Any = None
    """the host's own label for the call (its cost row, its AI log)"""
    max_tokens: int = 2000


@runtime_checkable
class LlmClient(Protocol):
    def ask_json(self, ask: JsonAsk) -> tuple[dict[str, Any], float]:
        """The reply's JSON and what the call really cost (USD; 0 for a replayed or fake call)."""
        ...


@runtime_checkable
class Prompts(Protocol):
    def get(self, name: str) -> str:
        """The prompt ``name``: ``explore.system``, ``explore.way_in``, ``script.system``, ``script.rewrite``,
        ``way_in.classify``."""
        ...


@dataclass
class Speech:
    """A line to say. ``previous``/``next``: the lines around it, so the read flows (not voiced)."""

    text: str
    voice: str
    model: str | None = None
    previous: str | None = None
    next: str | None = None
    language: str | None = None
    """None: the voice works it out (English lines are sent without one)"""


@dataclass
class Clip:
    audio: bytes
    ext: str
    usd: float = 0.0


@runtime_checkable
class Tts(Protocol):
    def say(self, speech: Speech) -> Clip: ...


@runtime_checkable
class Storage(Protocol):
    def folder(self, run_id: str) -> Path:
        """The run's take folder (made if missing)."""
        ...

    def publish(self, folder: Path) -> None:
        """The run's files are final (a host may copy them elsewhere)."""
        ...


@runtime_checkable
class FilmRenderer(Protocol):
    def render(self, take_folder: Path, out: Path, *, footage: Path | None = None) -> Path:
        """The finished film from ``plan.json``, the voice files it names and the take (or a host's own
        ``footage`` of it, played instead of ``take.mp4``)."""
        ...


@runtime_checkable
class Meter(Protocol):
    def cost(self, kind: str, label: str, usd: float, what: str) -> None:
        """``kind``: ``llm``, ``tts`` or ``browser``; ``label``: once per run and label."""
        ...


class LocalStorage:
    """Take folders under one directory (the core's default)."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def folder(self, run_id: str) -> Path:
        d = self.root / run_id
        d.mkdir(parents=True, exist_ok=True)
        return d

    def publish(self, folder: Path) -> None:
        return None


class TotalMeter:
    """Adds the costs up (the core's default)."""

    def __init__(self) -> None:
        self.usd = 0.0
        self.rows: list[tuple[str, str, float]] = []

    def cost(self, kind: str, label: str, usd: float, what: str) -> None:
        self.rows.append((kind, label, usd))
        self.usd += usd


@runtime_checkable
class TakeRecorder(Protocol):
    """A host's own recording of the take (:func:`.take.record`): started after the login check, so the login
    screens are never in it, and finished before the browser is let go."""

    async def start(self, page: Any) -> None: ...

    async def finish(self, clock: dict[str, Any]) -> dict[str, Any]:
        """``clock``: ``t0_ms`` (the take's start on the browser's clock), ``end_ms``, ``width``, ``height``.
        Returns what it wrote (for the run's log)."""
        ...


StepLook = Callable[[Any], Any]
"""A host's own look at a settled step of the take: called with the page, awaited, its dict kept with that
step's check under ``"host"`` (:func:`.take.keep` leaves it out of the checks file; the host reads it from
the checks it passed in). It must never fail the take: an exception is kept as ``{}``."""


@dataclass
class Runtime:
    """Every provider a run uses. :meth:`check` refuses a half-filled one."""

    browser: BrowserProvider
    agent: AgentRunner
    llm: LlmClient
    prompts: Prompts
    tts: Tts
    storage: Storage
    film: FilmRenderer
    meter: Meter
    events: Callable[[Path], Any]
    """the event channel of a take folder (:class:`.events.Channel` with the host's listeners)"""
    config: Config = field(default_factory=Config)
    hooks: Any = None
    """a host's own hooks, carried for it untouched (the core never calls them), or None"""

    def check(self) -> Runtime:
        need = {
            "browser": BrowserProvider,
            "agent": AgentRunner,
            "llm": LlmClient,
            "prompts": Prompts,
            "tts": Tts,
            "storage": Storage,
            "film": FilmRenderer,
            "meter": Meter,
        }
        missing = [name for name, proto in need.items() if not isinstance(getattr(self, name), proto)]
        if not callable(self.events):
            missing.append("events")
        if missing:
            raise TypeError(f"the runtime is missing: {', '.join(missing)}")
        return self

    def names(self) -> list[str]:
        return [f.name for f in fields(self)]
