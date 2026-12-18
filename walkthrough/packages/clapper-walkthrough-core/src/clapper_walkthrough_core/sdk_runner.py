"""The default :class:`.ports.AgentRunner`: Claude through the Agent SDK (Claude Code), serving the core's
browser tools as an in-process MCP server and nothing else (no shell, no files, no web tools, no settings of
the machine's). The host passes the agent's environment (``env``; it must hold the model's key or login),
how a message's usage is priced (``price``) and whether the CLI runs on a developer's own login
(``local_login``: it then resumes from its own local transcript)."""

from __future__ import annotations

import json
import os
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    PermissionResultAllow,
    PermissionResultDeny,
    ResultMessage,
    SessionKey,
    SessionStore,
    SessionStoreEntry,
    TextBlock,
    ToolPermissionContext,
    ToolUseBlock,
    create_sdk_mcp_server,
    query,
    tool,
)

from .ports import AgentTurn

SERVER = "walkthrough"
DENIED = "Only the browser tools are available."

_SAFE = re.compile(r"[^A-Za-z0-9._-]")


class FileSessionStore(SessionStore):
    """An Agent SDK ``SessionStore`` (append + load) in a folder: one JSONL file per session (and subpath).
    The project key is left out: the walkthrough folder is the scope, and its path may differ between the
    workers that run the phases."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def _path(self, key: SessionKey | dict[str, Any]) -> Path:
        name = _SAFE.sub("_", str(key["session_id"]))
        sub = key.get("subpath")
        if sub:
            name += "__" + _SAFE.sub("_", str(sub))
        return self.root / f"{name}.jsonl"

    def has(self, session_id: str) -> bool:
        p = self._path({"session_id": session_id})
        return p.is_file() and p.stat().st_size > 0

    async def append(self, key: SessionKey, entries: list[SessionStoreEntry]) -> None:
        if not entries:
            return
        self.root.mkdir(parents=True, exist_ok=True)
        lines = "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in entries)
        with self._path(key).open("a", encoding="utf-8") as f:
            f.write(lines)
            f.flush()
            os.fsync(f.fileno())

    async def load(self, key: SessionKey) -> list[SessionStoreEntry] | None:
        p = self._path(key)
        if not p.is_file():
            return None
        out: list[SessionStoreEntry] = []
        for line in p.read_text(encoding="utf-8").splitlines():
            if line.strip():
                try:
                    out.append(json.loads(line))
                except ValueError:  # a line cut short by a crash
                    continue
        return out or None


def session_store(out_dir: Path) -> FileSessionStore:
    """The walkthrough's conversation store. The SDK's optional methods (listing, deleting) are left as the
    protocol's defaults on purpose: the SDK checks for overrides and only appends and loads."""
    return FileSessionStore(out_dir / "agent")  # type: ignore[abstract]


Price = Callable[[dict[str, Any] | None, str], float]
"""what one API message cost (USD) from its usage and model"""


class SdkRunner:
    def __init__(
        self,
        *,
        env: Callable[[], dict[str, str]] | None = None,
        price: Price | None = None,
        local_login: Callable[[], bool] | None = None,
        query_: Callable[..., Any] | None = None,
        server: str = SERVER,
    ) -> None:
        self.env = env or dict
        self.price: Price = price or (lambda usage, model: 0.0)
        self.local_login = local_login or (lambda: False)
        self.query = query_ or query
        """the Agent SDK's ``query``; it starts Claude Code on :meth:`_options`, whose environment is only
        ``env()`` (tests/video/test_agent_env.py checks this call site and the environment it gives)"""
        self.server = server

    def with_query(self, query_: Callable[..., Any]) -> SdkRunner:
        """The same runner on another ``query`` (a stand-in for the SDK in tests)."""
        return SdkRunner(
            env=self.env, price=self.price, local_login=self.local_login, query_=query_, server=self.server
        )

    def can_resume(self, cwd: Path, session_id: str) -> bool:
        return session_store(cwd).has(session_id)

    def _options(
        self,
        tools: list[Any],
        system: str,
        model: str,
        max_turns: int,
        cwd: Path,
        store: FileSessionStore | None,
        blocked: Callable[[], str | None],
    ) -> Any:
        allowed = {f"mcp__{self.server}__{t.name}" for t in tools}

        async def gate(name: str, inp: dict[str, Any], ctx: ToolPermissionContext) -> Any:
            if name not in allowed:
                return PermissionResultDeny(message=DENIED)
            why = blocked()
            if why is not None:
                return PermissionResultDeny(message=why)
            return PermissionResultAllow()

        served = [tool(t.name, t.description, t.input_schema)(t.handler) for t in tools]
        return ClaudeAgentOptions(
            model=model,
            cwd=str(cwd),
            tools=[],
            allowed_tools=sorted(allowed),
            mcp_servers={self.server: create_sdk_mcp_server(name=self.server, version="1.0.0", tools=served)},
            can_use_tool=gate,
            permission_mode="default",
            setting_sources=[],
            max_turns=max_turns,
            env=self.env(),
            extra_args={"strict-mcp-config": None},
            system_prompt=system,
            session_store=store,
            session_store_flush="eager",
        )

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
        """One run of the agent; ``into`` is filled as it goes (its ``session_id`` is the conversation seen so
        far, ``spoke`` whether the agent said anything), so a caller still has them when the run fails."""
        turn = into if into is not None else AgentTurn(session_id=resume)
        # on a developer's own login the CLI resumes from its local transcript (same machine): the SDK can't
        # carry a Keychain login into the folder it resumes a stored session in
        local = bool(resume) and self.local_login()
        opts = self._options(
            tools, system, model, max_turns, cwd, None if local else session_store(cwd), blocked
        )
        if resume:
            opts.resume = resume

        async def prompt() -> Any:
            yield {"type": "user", "message": {"role": "user", "content": message}}

        priced: dict[str, float] = {}
        result: Any = None
        async for msg in self.query(prompt=prompt(), options=opts):
            sid = getattr(msg, "session_id", None)
            if isinstance(sid, str) and sid and sid != turn.session_id:
                turn.session_id = sid
                on_session(sid)  # kept at once: a cut run can still be carried on
            if isinstance(msg, AssistantMessage):
                turn.spoke = True
                if msg.message_id and msg.usage:
                    priced[msg.message_id] = self.price(msg.usage, msg.model or model)
                for b in msg.content:
                    line = ""
                    if isinstance(b, TextBlock) and b.text.strip():
                        line = "says: " + b.text.strip()[:200]
                    elif isinstance(b, ToolUseBlock):
                        args = {k: v for k, v in b.input.items() if k != "chapters"}
                        line = f"{b.name.split('__')[-1]} {args}"
                    if line:
                        turn.log.append(line)
                        on_line(line)
            if isinstance(msg, ResultMessage):
                result = msg
        reported = float(getattr(result, "total_cost_usd", 0.0) or 0.0)
        # a fresh run: the SDK's own total; a resumed one: its own messages priced (the CLI may carry the
        # conversation's earlier cost into its total, which was charged already)
        turn.cost_usd = sum(priced.values()) if resume else reported
        turn.turns = int(getattr(result, "num_turns", 0) or 0)
        return turn
