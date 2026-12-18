"""The local app's agent (``clapper-walkthrough serve``): the same walkthrough the plugin makes, driven here by
Claude through the Anthropic API on the person's own key, with no Claude Code needed.

It runs the same :class:`.run.Run` as the plugin: the app opens in a Chromium window, the person logs in there
themselves, the core's browser tools find the steps (their rules are in the tools: a risky press waits for the
person, password fields can't be typed into, the app's own site only), then the take, the script, the voice
and the film. Every question is a card in the app's Agent chat; a tool that asked waits right there for the
person's answer (the first answer counts), so Claude's turn simply goes on.

What it costs is counted from each response's usage at the list price (``cost.json`` in the take folder, shown
on the progress card); the key is only ever sent to Anthropic and never written into the folder.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any, Final

from clapper_walkthrough_core.explore import SYSTEM as EXPLORE_SYSTEM
from clapper_walkthrough_core.script import SCRIPT_SCHEMA

from .run import Run

log = logging.getLogger(__name__)

PRICES: Final = {
    "claude-sonnet-5-5": (2.00, 10.00, 0.10),
    "claude-opus-5-5": (4.00, 20.00, 0.20),
    "claude-haiku-5-5": (0.10, 0.50, 0.01),
}
"""US dollars per million tokens: input, output, cache read (a cache write is 1.25x input, 5-minute cache)"""
LABELS: Final = {
    "claude-sonnet-5-5": "Claude Sonnet 5.5",
    "claude-opus-5-5": "Claude Opus 5.5",
    "claude-haiku-5-5": "Claude Haiku 5.5",
}
FALLBACK: Final = {"claude-sonnet-5-5", "claude-opus-5-5"}
"""models with Anthropic's server-side fallback: a request one declines is answered by another"""
MAX_TURNS: Final = 80
SCRIPT_TRIES: Final = 5
LOCAL: Final = """

You run inside the person's own app on their computer. They see every question as a card and answer it
there: a tool that asks them waits for their answer and then returns it, so just carry on. Never ask them
anything in text; ask_person is the only way to ask."""
COST_FILE: Final = "cost.json"


def cost_of(usage: Any, model: str) -> float:
    """What one response cost (USD) from its usage, at the list price."""
    inp, out, read = PRICES.get(model, PRICES["claude-sonnet-5-5"])

    def n(name: str) -> int:
        return int(getattr(usage, name, 0) or 0)

    tokens = (
        n("input_tokens") * inp
        + n("cache_creation_input_tokens") * inp * 1.25
        + n("cache_read_input_tokens") * read
        + n("output_tokens") * out
    )
    return tokens / 1_000_000


def spent(folder: Path) -> dict[str, Any] | None:
    """The run's AI cost so far (``{"usd", "model", "calls"}``), or None."""
    try:
        got = json.loads((folder / COST_FILE).read_text())
    except (OSError, ValueError):
        return None
    return got if isinstance(got, dict) else None


class StoppedError(Exception):
    """The run stopped (failed, or the person stopped it) while waiting."""


def _blocks(res: dict[str, Any]) -> list[dict[str, Any]]:
    """A core tool's answer as tool-result content (its text and any screenshot)."""
    out: list[dict[str, Any]] = []
    for c in res.get("content", []):
        if c.get("type") == "text" and c.get("text"):
            out.append({"type": "text", "text": str(c["text"])})
        elif c.get("type") == "image" and c.get("data"):
            src = {"type": "base64", "media_type": c.get("mimeType") or "image/jpeg", "data": c["data"]}
            out.append({"type": "image", "source": src})
    return out or [{"type": "text", "text": "(no output)"}]


class Maker:
    """One walkthrough made by the local app's agent."""

    def __init__(self, run: Run, client: Any, model: str, *, max_turns: int = MAX_TURNS) -> None:
        self.run, self.client, self.model, self.max_turns = run, client, model, max_turns
        earlier = spent(run.folder) or {}  # a walkthrough tried again counts on from what it cost before
        self.usd = float(earlier.get("usd") or 0.0)
        self.calls = int(earlier.get("calls") or 0)
        self.stop_asked = False

    # ---------------------------------------------------------------- the model
    def _save_cost(self) -> None:
        (self.run.folder / COST_FILE).write_text(
            json.dumps({"usd": round(self.usd, 4), "model": self.model, "calls": self.calls})
        )

    async def _call(self, *, system: str, tools: list[dict[str, Any]], messages: list[dict[str, Any]]) -> Any:
        extra: dict[str, Any] = {}
        if self.model in FALLBACK:
            extra = {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"}
        r = await self.client.beta.messages.create(
            model=self.model, max_tokens=16000, system=system, tools=tools, messages=messages,
            cache_control={"type": "ephemeral"}, output_config={"effort": "medium"}, **extra,
        )  # fmt: skip
        self.calls += 1
        self.usd += cost_of(r.usage, getattr(r, "model", None) or self.model)
        self._save_cost()
        if r.stop_reason == "refusal":
            raise StoppedError(self.run.fail("Claude declined to go on with this task.", "error"))
        return r

    # ---------------------------------------------------------------- the person
    async def _answered(self) -> str:
        """Wait for the person's answers to the open question (and any that follows it, like "Show me" then
        "Done"); what the agent is told."""
        told = ""
        while self.run.qid:
            if self.run.stage == "failed" or self.stop_asked:
                raise StoppedError("stopped")
            got = self.run.channel.answer_of(self.run.qid)
            if got is None:
                await asyncio.sleep(0.4)
                continue
            told = await self.run._settle(got)
        return told

    async def _login(self) -> str | None:
        """Open the app; the person logs in in the window if it asks. The page once inside, or None."""
        said = await self.run.open()
        while self.run.stage != "failed" and not self.stop_asked:
            if self.run.logged_in and not self.run.login_q:
                return said
            got = await self.run.wait_for_person(10)
            if self.run.logged_in and got.startswith("You're inside"):
                return got
        return None

    # ---------------------------------------------------------------- finding the steps
    async def _explore(self, said: str) -> bool:
        run = self.run
        assert run.ex is not None
        tools = [
            {"name": t.name, "description": t.description, "input_schema": t.input_schema}
            for t in run.ex.tools()
        ]
        messages: list[dict[str, Any]] = [
            {"role": "user", "content": f"Task: {run.task}\nApp: {run.url}\n\n{said}"}
        ]
        nudges = 0
        for _ in range(self.max_turns):
            if self.stop_asked:
                raise StoppedError("stopped")
            r = await self._call(system=EXPLORE_SYSTEM + LOCAL, tools=tools, messages=messages)
            messages.append({"role": "assistant", "content": r.content})
            uses = [b for b in r.content if getattr(b, "type", "") == "tool_use"]
            if not uses:
                if run.ex.finished or run.ex.gave_up or nudges >= 2:
                    break
                nudges += 1
                messages.append(
                    {
                        "role": "user",
                        "content": "Carry on with the tools: finish with chapters when the task is done, or give_up.",
                    }
                )
                continue
            results = []
            for b in uses:
                res = await run.tool(b.name, dict(b.input or {}))
                if run.stage == "failed":
                    return False
                content = _blocks(res)
                if run.qid:  # the tool asked the person: their answer is its result
                    content = [{"type": "text", "text": await self._answered()}]
                    res = {}
                results.append({"type": "tool_result", "tool_use_id": b.id, "content": content,
                                **({"is_error": True} if res.get("is_error") else {})})  # fmt: skip
            messages.append({"role": "user", "content": results})
            if run.ex.finished or run.ex.gave_up:
                break
        if run.ex.gave_up:
            run.fail(f"The task can't be done in this app: {run.ex.gave_up}", "no_steps")
            return False
        if not run.ex.finished:
            run.fail("I couldn't find all the steps of this task. Try saying it another way.", "no_steps")
            return False
        return True

    # ---------------------------------------------------------------- the take, the script, the film
    async def _take(self) -> bool:
        for _ in range(2):
            said = await self.run.record_take()
            if self.run.stage == "failed":
                return False
            if said.startswith("Recorded"):
                return True
        self.run.fail("A page kept loading during the recording. Try again.", "error")
        return False

    async def _script(self) -> bool:
        run = self.run
        run.progress("script", "Writing the voice-over")
        sw = run.script_windows()
        tools = [{"name": "fit_script", "description": "Check and keep the script. Fix what it lists, call again.",
                  "input_schema": SCRIPT_SCHEMA}]  # fmt: skip
        budgets = json.dumps(sw["budgets"])
        messages: list[dict[str, Any]] = [{"role": "user", "content": (
            f"{sw['brief']}\n\nEach step's line fits at most this many words: {budgets}.\n"
            "Write the script and pass it to fit_script. If it lists problems, fix them and call it again."
        )}]  # fmt: skip
        ok = False
        for _ in range(SCRIPT_TRIES):
            r = await self._call(system=sw["instructions"], tools=tools, messages=messages)
            messages.append({"role": "assistant", "content": r.content})
            uses = [b for b in r.content if getattr(b, "type", "") == "tool_use"]
            if not uses:
                if (run.folder / "script.json").is_file():
                    break
                messages.append({"role": "user", "content": "Pass the script to fit_script."})
                continue
            results = []
            for b in uses:
                try:
                    got = run.fit_script(dict(b.input or {}))
                except (KeyError, TypeError, ValueError) as e:
                    got = {"ok": False, "problems": [f"the script's shape: {type(e).__name__}"]}
                ok = ok or bool(got.get("ok"))
                results.append({"type": "tool_result", "tool_use_id": b.id, "content": json.dumps(got)})
            messages.append({"role": "user", "content": results})
            if ok:
                break
        if not (run.folder / "script.json").is_file():
            run.fail("The voice-over script couldn't be written. Try again.", "error")
            return False
        return True

    # ---------------------------------------------------------------- the whole run
    async def go(self) -> None:
        """Make the walkthrough; every failure is told on the run's channel (never raises)."""
        import anthropic

        run = self.run
        try:
            said = await self._login()
            if said is None:
                return
            from .app_api import apply_override

            apply_override(run.home, run.folder, run.url)
            if not await self._explore(said):
                return
            if not await self._take() or not await self._script():
                return
            await run.make_video()
        except StoppedError:
            run.stopped("Stopped.")
        except anthropic.AuthenticationError:
            run.fail("Anthropic refused your key. Check it in Connectors.", "error")
        except anthropic.PermissionDeniedError:
            run.fail("Your Anthropic key can't use this model. Pick another in Settings.", "error")
        except anthropic.APIStatusError as e:
            run.fail(f"Claude didn't answer (error {e.status_code}). Try again in a minute.", "error")
        except anthropic.APIConnectionError:
            run.fail("I couldn't reach Anthropic. Check the internet connection and try again.", "error")
        except Exception:
            log.warning("the walkthrough stopped", exc_info=True)
            run.fail("Something went wrong. Try again.", "error")
        finally:
            with contextlib.suppress(Exception):
                await run.browser.stop()

    def stop(self) -> None:
        self.stop_asked = True


class Agent:
    """The local app's makers: one walkthrough at a time (one browser window), on a loop of its own."""

    def __init__(self, home: Path, out: Path, *, client: Callable[[str], Any] | None = None,
                 browser: Callable[[], Any] | None = None) -> None:  # fmt: skip
        self.home, self.out = home, out
        self._client = client
        self._browser = browser
        self.loop = asyncio.new_event_loop()
        self.makers: dict[str, Maker] = {}
        self.thread = threading.Thread(target=self.loop.run_forever, daemon=True, name="agent")
        self.thread.start()

    def client(self, key: str) -> Any:
        if self._client is not None:
            return self._client(key)
        import anthropic

        return anthropic.AsyncAnthropic(api_key=key, max_retries=3)

    def busy(self) -> Maker | None:
        return next((m for m in self.makers.values() if m.run.stage not in ("done", "failed")), None)

    def start(self, folder: Path, url: str, task: str, key: str, model: str) -> Maker:
        from .keys import Settings
        from .local_browser import LocalBrowser

        def build() -> Maker:
            hidden = os.environ.get("CLAPPER_WALKTHROUGH_HIDDEN_WINDOW") == "1"  # tests: no window on screen
            browser = self._browser() if self._browser else LocalBrowser(headless_window=hidden)
            run = Run(url, task, home=self.home, out=self.out, browser=browser,
                      voice_name=Settings(self.home).voice(), folder=folder, in_chat=False)  # fmt: skip
            run.save_state()
            return Maker(run, self.client(key), model)

        maker = build()
        self.makers[folder.name] = maker
        asyncio.run_coroutine_threadsafe(maker.go(), self.loop)
        return maker

    def say(self, name: str, text: str, link: str) -> str | None:
        """Words the person typed in a chat while its walkthrough runs: a sign-in link for the login, or the
        answer to "Tell me". What it did, or None when nothing waits for words."""
        m = self.makers.get(name)
        if m is None or m.run.stage in ("done", "failed"):
            return None
        run = m.run
        if link and (run.login_q or run.code_q) and not run.logged_in:
            target = run.code_q or run.login_q
            run.channel.answer(target, {"value": "link", "link": link}, "page")
            return "link"
        q = run.channel.find(run.qid) if run.qid else None
        if q is not None and any(o.get("value") == "text" for o in q.options):
            run.channel.answer(run.qid, {"value": "text", "text": text[:2000]}, "page")
            return "text"
        return None

    def stop(self, name: str) -> bool:
        m = self.makers.get(name)
        if m is None or m.run.stage in ("done", "failed"):
            return False
        m.stop()
        if not m.run.qid and m.run.stage == "login":
            m.run.stopped("Stopped.")
        return True

    def close(self) -> None:
        for m in self.makers.values():
            m.stop()
            m.run.stopped("The app was closed or restarted before this walkthrough finished.")
        with contextlib.suppress(Exception):
            self.loop.call_soon_threadsafe(self.loop.stop)
