"""The event channel: everything the person must see or answer during a run, in one stream.

Every event is plain JSON: ``run``, ``seq``, ``at``, ``kind``, a plain-words ``text`` and ``data``; a question
also has an ``id`` and its allowed ``options``. Events are appended to ``<take folder>/events-person.jsonl``
as they happen, so a listener that joins late (or after a restart) reads them back (:meth:`Channel.history`,
:meth:`Channel.pending`).

A run never blocks on the person: :meth:`Channel.ask` puts the question out and returns at once; the run saves
its state and stops (:class:`Suspend`), and goes on when an answer is there (:meth:`Channel.answer_of`,
:meth:`Channel.wait`). Any listener may answer; the **first answer wins** and is written to the log (the
others are told it is answered, :meth:`Listener.on_answered`); later answers are ignored. A question can
also end without an answer (:meth:`Channel.close`: the login finished by itself, nobody came back).

Listeners are optional and several can listen at once: a chat, a local web page, a desktop notification.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import re
import time
from collections.abc import Callable, Iterator, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Final, Literal, Protocol, cast

Kind = Literal[
    "login_needed",
    "code_needed",
    "risky_action",
    "stuck",
    "browser_crashed",
    "setup_missing",
    "progress",
    "done",
    "failed",
]
KINDS: Final[tuple[str, ...]] = (
    "login_needed",
    "code_needed",
    "risky_action",
    "stuck",
    "browser_crashed",
    "setup_missing",
    "progress",
    "done",
    "failed",
)
"""what a run tells the person (each has a plain-words ``text``):

- ``login_needed``: a login screen is open (``data``: ``host``, the ``live_view_url``); ends by itself once
  the person is in (:meth:`Channel.close`), or is answered with a pasted sign-in link (``link``) or ``done``;
- ``code_needed``: a one-time code or "check your email" screen (typed in the window, or a pasted link);
- ``risky_action``: the agent wants to press something that can send, change or delete something real;
  answers ``press`` / ``point`` (the video only points at it) / ``skip``;
- ``stuck``: the agent (or the way in, or a page still loading) needs the person: ``options`` say which
  answers fit, free text is ``{"value": "text", "text": ...}``;
- ``browser_crashed``: the browser crashed, closed or stopped answering (``data.reason``: a code of
  :data:`REASONS`);
- ``setup_missing``: something the run needs isn't installed or set up;
- ``progress``: a stage changed (``data``: the stages, how far);
- ``done``: the video is ready; ``failed``: the run can't finish (``data.reason``: a code of :data:`REASONS`,
  and a plain message, never an error's own text or a stack trace).

Everything in an event is cleaned (:func:`clean`): plain JSON only, and no endpoints, links with tokens,
machine paths, tracebacks or keys, whatever a caller passes; raw errors belong in the host's logs."""
QUESTIONS: Final = frozenset({"login_needed", "code_needed", "risky_action", "stuck", "setup_missing"})
"""the kinds that wait for an answer (or a close)"""
FILE: Final = "events-person.jsonl"
"""in the take folder"""
REASONS: Final = frozenset(
    {"timeout", "unavailable", "out_of_minutes", "crashed", "page_loading", "no_steps", "no_login", "stopped",
     "render", "error",
     # the browser service closed the browser itself (its hard limits, its watchdog) or had none free
     "idle", "max_time", "unresponsive", "host_lost", "start_failed", "shutdown", "busy", "hold_expired"}
)  # fmt: skip
"""why a ``browser_crashed`` or ``failed`` event happened: a fixed code (``data.reason``), never an error's
own text (that goes to the host's logs only)"""
LINKS: Final = frozenset({"live_view_url", "still"})
"""data keys that are links the person opens on purpose (kept as they are)"""
_SECRETS: Final = (
    re.compile(r"\b(?:wss?|file)://\S+", re.IGNORECASE),  # CDP and socket endpoints, local files
    re.compile(r"\bhttps?://\S*[?&#]\S*", re.IGNORECASE),  # a link with a query or fragment (tokens, keys)
    re.compile(r"(?<![\w.])/(?:Users|home|private|tmp|var|etc|root|opt|srv|app)/\S*"),  # paths on a machine
    re.compile(r"Traceback \(most recent call last\).*", re.DOTALL),
    re.compile(r"\b(?:sk|pk|rk|bb|key|tok)[-_][A-Za-z0-9_-]{12,}\b"),  # key-like strings
)
REDACTED: Final = "[hidden]"


def clean(value: Any, key: str = "") -> Any:
    """``value`` as an event may carry it: plain JSON only (an exception or any other object is refused),
    strings with endpoints, links with queries, machine paths, tracebacks and key-like strings hidden.
    ``key``: a link in :data:`LINKS` is kept."""
    if isinstance(value, BaseException):
        raise TypeError("an event never carries an exception: log it, give a reason code")
    if isinstance(value, str):
        if key in LINKS:
            return value
        for pat in _SECRETS:
            value = pat.sub(REDACTED, value)
        return value
    if value is None or isinstance(value, bool | int | float):
        return value
    if isinstance(value, dict):
        return {str(k): clean(v, str(k)) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [clean(v, key) for v in value]
    raise TypeError(f"an event carries plain JSON only, not {type(value).__name__}")


@dataclass
class Event:
    kind: str
    text: str
    data: dict[str, Any] = field(default_factory=dict)
    run: str = ""
    seq: int = 0
    at: float = 0.0
    id: str = ""
    """a question's id (``q<seq>``); empty for a notice"""
    options: list[dict[str, str]] = field(default_factory=list)
    refs: dict[str, Any] = field(default_factory=dict)
    """what each listener made of it (a chat message id…), by listener name: where it is answered"""

    @property
    def question(self) -> bool:
        return bool(self.id)

    def as_json(self) -> dict[str, Any]:
        d = asdict(self)
        return {k: v for k, v in d.items() if v not in ("", [], {}) or k in ("kind", "text", "seq")}


class Listener(Protocol):
    """One place the person sees the run (a chat, a web page, a notification). ``name`` keys its refs."""

    name: str

    def on_event(self, event: Event) -> Any:
        """Show ``event``; returns a ref (where it is shown, e.g. a message id) or None."""
        ...


class Answers(Protocol):
    """A listener the channel asks for an answer it may hold (e.g. a chat card the person pressed)."""

    def poll(self, event: Event, ref: Any) -> dict[str, Any] | None: ...


class Closes(Protocol):
    def on_answered(self, event: Event, ref: Any, answer: dict[str, Any] | None, how: str) -> None:
        """``event`` is settled: answered elsewhere (``how`` = who answered) or closed (``how`` = why)."""
        ...


class Suspend(Exception):  # noqa: N818 - a signal, not an error
    """The run waits on the person: its state is saved, it stops here and goes on when ``question`` has an
    answer."""

    def __init__(self, question: str, why: str = "waiting for the person") -> None:
        super().__init__(why)
        self.question = question


class Channel:
    """The run's event channel over the take folder's ``events-person.jsonl``."""

    def __init__(
        self,
        folder: Path,
        run: str = "",
        listeners: Sequence[Listener] = (),
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.folder = folder
        self.run = run
        self.listeners: list[Listener] = list(listeners)
        self.clock = clock

    @property
    def path(self) -> Path:
        return self.folder / FILE

    def subscribe(self, listener: Listener) -> None:
        self.listeners.append(listener)

    # --- the log ------------------------------------------------------------------------------------
    @contextlib.contextmanager
    def _locked(self) -> Iterator[None]:
        self.folder.mkdir(parents=True, exist_ok=True)
        with (self.folder / f"{FILE}.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lock, fcntl.LOCK_UN)

    def _lines(self) -> list[dict[str, Any]]:
        if not self.path.is_file():
            return []
        out = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                with contextlib.suppress(ValueError):  # a line cut short by a crash
                    out.append(json.loads(line))
        return out

    def _append(self, row: dict[str, Any]) -> None:
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    def _next_seq(self, lines: list[dict[str, Any]]) -> int:
        return max((int(x.get("seq") or 0) for x in lines), default=0) + 1

    def history(self) -> list[Event]:
        """Every event so far, with the refs the listeners gave it (for a listener joining late)."""
        events: dict[int, Event] = {}
        for x in self._lines():
            if x.get("kind") == "ref":
                ev = next((e for e in events.values() if e.id == x.get("of")), None)
                if ev is not None:
                    ev.refs[str(x.get("by"))] = x.get("ref")
            elif x.get("kind") not in ("answer", "closed"):
                known = {k: x[k] for k in Event.__dataclass_fields__ if k in x}
                ev = Event(**known)
                events[ev.seq] = ev
        return list(events.values())

    def find(self, qid: str) -> Event | None:
        return next((e for e in self.history() if e.id == qid), None)

    def by_ref(self, listener: str, ref: Any) -> Event | None:
        """The question a listener showed as ``ref`` (e.g. the chat card with that message id)."""
        return next((e for e in self.history() if e.id and e.refs.get(listener) == ref), None)

    def settled(self, qid: str) -> dict[str, Any] | None:
        """How a question ended: ``{"answer": ..., "by": ...}`` or ``{"closed": why}``; None while open."""
        for x in self._lines():
            if x.get("of") == qid and x.get("kind") == "answer":
                return {"answer": x.get("answer"), "by": x.get("by")}
            if x.get("of") == qid and x.get("kind") == "closed":
                return {"closed": x.get("why")}
        return None

    def pending(self) -> list[Event]:
        """The questions still waiting for the person."""
        return [e for e in self.history() if e.id and self.settled(e.id) is None]

    # --- telling and asking -------------------------------------------------------------------------
    def emit(self, kind: str, text: str, **data: Any) -> Event:
        """Tell the person something (no answer): logged, then shown by every listener."""
        return self._put(kind, text, data, question=False, options=[])

    def ask(self, kind: str, text: str, options: Sequence[dict[str, str]] = (), **data: Any) -> Event:
        """Put a question to the person; returns at once (the run stops on :class:`Suspend` and goes on when
        :meth:`answer_of` has an answer)."""
        if kind not in QUESTIONS:
            raise ValueError(f"{kind!r} is not a question")
        return self._put(kind, text, data, question=True, options=list(options))

    def _put(
        self, kind: str, text: str, data: dict[str, Any], *, question: bool, options: list[dict[str, str]]
    ) -> Event:
        if kind not in KINDS:
            raise ValueError(f"unknown event kind {kind!r}")
        if kind in ("browser_crashed", "failed") and data.get("reason") not in REASONS:
            raise ValueError(f"a {kind} event needs a reason code ({', '.join(sorted(REASONS))})")
        text, data, options = clean(text), clean(data), clean(options)
        with self._locked():
            seq = self._next_seq(self._lines())
            ev = Event(
                kind=kind, text=text, data=dict(data), run=self.run, seq=seq, at=round(self.clock(), 3),
                id=f"q{seq}" if question else "", options=options,
            )  # fmt: skip
            self._append(ev.as_json())
        for lis in self.listeners:
            ref = lis.on_event(ev)
            if ref is not None:
                ev.refs[lis.name] = ref
                if ev.id:
                    with self._locked():
                        self._append({"kind": "ref", "of": ev.id, "by": lis.name, "ref": ref})
        return ev

    def answer(self, qid: str, answer: dict[str, Any], by: str) -> dict[str, Any]:
        """``by`` answered ``qid``. The first answer wins: returns the answer that counts (an earlier one when
        there was one; ``answer`` itself when the question was closed already, though it is not logged)."""
        with self._locked():
            done = self.settled(qid)
            if done is not None:
                got = done.get("answer")
                return cast(dict[str, Any], got) if isinstance(got, dict) else answer
            self._append(
                {"kind": "answer", "of": qid, "answer": answer, "by": by, "at": round(self.clock(), 3)}
            )
        self._settle(qid, answer, by)
        return answer

    def close(self, qid: str, why: str) -> None:
        """End a question without an answer (``why``: e.g. ``done`` when the login finished by itself,
        ``gave_up`` when nobody came back in time). Nothing after it counts as an answer."""
        with self._locked():
            if self.settled(qid) is not None:
                return
            self._append({"kind": "closed", "of": qid, "why": why, "at": round(self.clock(), 3)})
        self._settle(qid, None, why)

    def _settle(self, qid: str, answer: dict[str, Any] | None, how: str) -> None:
        ev = self.find(qid)
        if ev is None:
            return
        for lis in self.listeners:
            if hasattr(lis, "on_answered") and lis.name != how:
                cast(Closes, lis).on_answered(ev, ev.refs.get(lis.name), answer, how)

    def answer_of(self, qid: str) -> dict[str, Any] | None:
        """The answer to ``qid``: the logged one, else the first a listener holds (then logged: it wins)."""
        done = self.settled(qid)
        if done is not None:
            got = done.get("answer")
            return cast(dict[str, Any], got) if isinstance(got, dict) else None
        ev = self.find(qid)
        if ev is None:
            return None
        for lis in self.listeners:
            if hasattr(lis, "poll"):
                got = cast(Answers, lis).poll(ev, ev.refs.get(lis.name))
                if got is not None:
                    return self.answer(qid, got, lis.name)
        return None

    def need(self, qid: str) -> dict[str, Any]:
        """The answer to ``qid``, or :class:`Suspend` while there is none."""
        got = self.answer_of(qid)
        if got is None:
            raise Suspend(qid)
        return got

    async def wait(
        self, qid: str, *, poll_s: float = 1.0, timeout_s: float | None = None
    ) -> dict[str, Any] | None:
        """Wait in place for the answer (a run on the person's own machine); None after ``timeout_s``."""
        import asyncio

        end = None if timeout_s is None else self.clock() + timeout_s
        while True:
            got = self.answer_of(qid)
            if got is not None or (end is not None and self.clock() >= end):
                return got
            await asyncio.sleep(poll_s)
