"""One walkthrough on the person's machine: open the app, hand the login to the person, let the agent find the
steps with the core's browser tools, record the take, voice the script and make the film.

Everything the person sees or answers goes through the core's event channel (:mod:`clapper_walkthrough_core.events`), into the
take folder's ``events-person.jsonl``: the chat (through the tool server), the local web page and desktop
notifications all read it, and any of them may answer (the first answer counts).

The rules that matter are enforced here and in the core's tools, never asked of the agent: a risky press
waits for the person (Press / Only point / Skip), password and code fields can't be typed into, "go to"
stays on the app's own site, nothing the person types while logging in is read, and the login screens are
never recorded (the take starts from the saved login, in a fresh browser).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import re
import shutil
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Final
from urllib.parse import urlsplit

from clapper_walkthrough_core import events as ev
from clapper_walkthrough_core import guard, prompts, take
from clapper_walkthrough_core import page as pg
from clapper_walkthrough_core.explore import WAITING, Explorer, Pending
from clapper_walkthrough_core.login import LinkRefusedError, check_pasted_link, login_kinds
from clapper_walkthrough_core.script import (
    SCRIPT_SCHEMA,
    SECONDS_PER_WORD,
    Script,
    brief,
    crossed,
    place,
    windows,
    words,
)
from clapper_walkthrough_core.script import voice as speak
from clapper_walkthrough_core.steps import Step, Steps

from . import brand, film, notify, voice
from .local_browser import TAKE, LocalBrowser
from .vault import Vault

log = logging.getLogger(__name__)

RISKY_OPTIONS: Final = [
    {"value": "press", "label": "Press it"},
    {"value": "point", "label": "Only point at it"},
    {"value": "skip", "label": "Skip this step"},
]
STUCK_OPTIONS: Final = [
    {"value": "show", "label": "Show me: I'll do it in the window"},
    {"value": "text", "label": "Tell me"},
]
DONE_OPTIONS: Final = [{"value": "done", "label": "Done"}]
LOGIN_WAIT_S: Final = 15 * 60
LEAST_WORDS: Final = 6
"""a step's line may always have this many words, so it reads naturally: one longer than its moment is sped
up a little (up to 1.25x), then the take holds on the step while it finishes"""
LOCAL_WAITING: Final = "This needs the person. Ask them in the chat, then pass their answer with answer."
CHECK_EMAIL = re.compile(
    r"check your (e-?mail|inbox)|we (sent|emailed) you a (sign.?in|login|magic) link", re.I
)
PERSON_CLICKS: Final = r"""(() => {
  if (window.__wtPerson) return; window.__wtPerson = true;
  const text = (s) => (s || '').replace(/\s+/g, ' ').trim();
  const roleOf = (el) => {
    const r = el.getAttribute('role'); if (r) return r;
    const t = el.tagName.toLowerCase(), ty = (el.getAttribute('type') || 'text').toLowerCase();
    if (t === 'a') return 'link';
    if (t === 'button' || t === 'summary') return 'button';
    if (t === 'input' && ['button', 'submit', 'reset', 'image'].includes(ty)) return 'button';
    return t;
  };
  const nameOf = (el) => text(el.getAttribute('aria-label') || el.innerText || el.value || el.title || '').slice(0, 80);
  addEventListener('click', (e) => {
    if (sessionStorage.getItem('__wtShow') !== '1') return;
    const el = e.target.closest('a[href],button,summary,[role=button],[role=link],[role=tab],[role=menuitem],input[type=submit],input[type=button]');
    if (!el) return;
    try {
      const got = JSON.parse(sessionStorage.getItem('__wtClicks') || '[]');
      got.push({role: roleOf(el), name: nameOf(el), url: location.href});
      sessionStorage.setItem('__wtClicks', JSON.stringify(got));
    } catch (err) {}
  }, true);
})()"""


def slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return s[:48] or "walkthrough"


LOGIN_HANDOFF = (
    "Tell the person this in the chat now, as text, before you call wait_for_person (it blocks, and "
    'the chat stays silent while it waits): "A Chromium window is open on the login screen. Log in '
    "there yourself (password, code or single sign-on: nothing you type is read). If you get an emailed "
    "sign-in link, paste it here.\" Then call wait_for_person until they're in; a link they paste goes "
    "in answer(choice='link', link=...)."
)
"""open_app's answer on a login screen: the hand-off goes to the chat before the blocking wait"""


def recorded(seconds: float) -> str:
    """record_take's answer once the take is made: both next steps, for a video or an article"""
    return f"Recorded: {round(seconds, 1)} s. Next: script_windows for a video, or article_material for an article."


class Run:
    def __init__(
        self,
        url: str,
        task: str,
        *,
        home: Path,
        out: Path,
        listeners: Sequence[Any] = (),
        browser: LocalBrowser | None = None,
        voice_name: str | None = None,
        live_url: str = "",
        clock: Callable[[], float] = time.time,
        folder: Path | None = None,
        in_chat: bool = True,
    ) -> None:
        self.url, self.task = url, task
        self.id = time.strftime("%Y%m%d-%H%M%S")
        self.folder = folder or out / f"{slug(task)}-{self.id}"
        self.in_chat = in_chat
        """the agent tells the person things in a chat (Claude Code); False in the local app, where the
        person sees every card themselves"""
        self.first_look: dict[str, Any] = {}
        """the brand as the first page showed it (often the login screen, which carries the brand best)"""
        self.folder.mkdir(parents=True, exist_ok=True)
        self.channel = ev.Channel(self.folder, run=self.id, listeners=listeners)
        self.vault = Vault(home)
        self.home = home
        self.browser = browser or LocalBrowser()
        self.browser.live_path = self.folder / "live.jpg"
        self.voice_name = voice_name
        self.live_url = live_url
        self.clock = clock
        self.started = clock()
        self.stage = "opening"
        self.ex: Explorer | None = None
        self.pending: Pending | None = None
        self.qid = ""
        self.login_q = ""
        self.code_q = ""
        self.logged_in = False
        self.showing = False
        self.video: Path | None = None
        self._login_task: asyncio.Task[None] | None = None
        self._links: set[str] = set()
        self._beat: asyncio.Task[None] | None = None
        self.login_hosts: set[str] = set()
        """hosts this login's own redirects went through (a sign-in provider): a pasted link may go there"""

    @property
    def host(self) -> str:
        return (urlsplit(self.url).hostname or "").lower()

    # ---------------------------------------------------------------- telling the person
    def save_state(self) -> None:
        """``run.json``: what the local page (its own process) needs to know about this run, and that it's
        still alive."""
        state = {"task": self.task, "url": self.url, "stage": self.stage, "pid": os.getpid(),
                 "alive_at": round(self.clock(), 1), "video": bool(self.video)}  # fmt: skip
        tmp = self.folder / "run.json.tmp"
        tmp.write_text(json.dumps(state))
        tmp.replace(self.folder / "run.json")

    async def _heartbeat(self) -> None:
        while self.stage not in ("done", "failed"):
            self.save_state()
            await asyncio.sleep(5)
        self.save_state()

    def stopped(
        self, text: str = "The Claude Code session making this video ended before it finished."
    ) -> None:
        """The session making this run went away before it finished."""
        if self.stage not in ("done", "failed"):
            self.fail(text, "stopped")

    def progress(self, stage: str, text: str, left_s: float | None = None, **more: Any) -> None:
        self.stage = stage
        self.save_state()
        data: dict[str, Any] = {"stage": stage, **more}
        if left_s is not None:
            data["left_s"] = round(left_s)
        self.channel.emit("progress", text, **data)

    def fail(self, text: str, reason: str) -> str:
        self.stage = "failed"
        self.save_state()
        for q in self.channel.pending():  # nothing waits for the person any more
            self.channel.close(q.id, "stopped")
        self.channel.emit("failed", text, reason=reason)
        return f"Stopped: {text}"

    # ---------------------------------------------------------------- open and log in
    def _loads(self, events: list[dict[str, Any]]) -> dict[int, tuple[float, float]]:
        """Each step's loading in the take (its readiness checks): long loading plays faster in the film."""
        from clapper_walkthrough_core import film_time
        from clapper_walkthrough_core import ready as rd
        from clapper_walkthrough_core.take import CHECKS

        try:
            checks = json.loads((self.folder / CHECKS).read_text())
        except (OSError, ValueError):
            return {}
        return film_time.loads_of(checks if isinstance(checks, list) else [], events, rd.QUIET_S)

    async def open(self) -> str:
        """Open the app in a window. A login screen: the person logs in themselves (the step returns at once:
        call ``wait_for_person``)."""
        self.vault.sweep()
        self.save_state()
        self._beat = asyncio.ensure_future(self._heartbeat())
        page = await self.browser.open_window(self.vault.load(self.host))
        await page.add_init_script(PERSON_CLICKS)
        guard.with_timeouts(page)
        try:
            await page.goto(self.url, wait_until="domcontentloaded")
        except Exception:
            return self.fail(f"I can't open {self.host}. Is the address right and the app running?", "error")
        await pg.settle(page)
        self.first_look = await brand.reading(page)
        self.ex = Explorer(
            page=page, task=self.task, app=self.url, out_dir=self.folder, ask=self._ask, on_pending=self._keep
        )
        if login_kinds(await page.content(), page.url):
            self._ask_login()
            return LOGIN_HANDOFF
        self.logged_in = True
        await self._save_login()
        self.progress("explore", "Finding the steps")
        return await self._inside()

    async def _inside(self) -> str:
        assert self.ex is not None
        said = await self._read_brand()
        look = await self.ex._look()
        return (
            f"You're inside the app. {said}\n\nHow to work:\n{prompts.EXPLORE}\n\n"
            f"The page:\n{look['content'][0]['text']}"
        )

    async def _read_brand(self) -> str:
        """The app's own brand for the film, read once from the app (and its marketing home page)."""
        if (self.folder / brand.FILE).is_file() or self.ex is None:
            return ""
        got = await brand.read(self.ex.page, self.url, self.folder, also=[self.first_look])
        self.progress("explore", "Read the app's brand", brand=brand.summary(got))
        if not self.in_chat:
            return "The app's brand was read and shown to the person."
        return (
            f"The app's brand, read from it: {brand.summary(got)}. Show it to the person and ask if it's right "
            "(they can also correct it on the local page); fix it with set_brand."
        )

    def _ask_login(self) -> None:
        kinds = []
        q = self.channel.ask(
            "login_needed",
            f"Log in to {self.host} in the Chromium window that opened (it's in front now). Type your password, "
            "code or single sign-on there yourself: nothing you type is read or recorded.",
            host=self.host, kinds=kinds, window="the Chromium window that opened", live_view_url=self.live_url,
        )  # fmt: skip
        self.login_q = q.id
        self.stage = "login"
        self.browser.watch_live(True)
        asyncio.ensure_future(self._front())
        self._login_task = asyncio.ensure_future(self._watching())

    async def _watching(self) -> None:
        try:
            await self._watch_login()
        except Exception:
            log.warning("the login watch stopped", exc_info=True)
            self.fail("Something went wrong while waiting for the login. Start again.", "error")

    def _seen(self, url: str) -> None:
        host = (urlsplit(url).hostname or "").lower()
        if host and urlsplit(url).scheme == "https":
            self.login_hosts.add(host)

    async def _watch_login(self) -> None:
        """Watch the window until the person is in (two looks in a row with no login screen), never reading
        what they type. A one-time code or "check your email" screen is told as ``code_needed``; a sign-in link
        pasted on the page or in the chat is opened (the app's own site only)."""
        assert self.ex is not None
        deadline, clear = self.clock() + LOGIN_WAIT_S, 0
        watched = self.browser.page
        if watched is not None:  # every page the login's redirects open (its sign-in provider)
            watched.on("framenavigated", lambda f: f == watched.main_frame and self._seen(f.url))
        while self.clock() < deadline:
            page = self.browser.page
            if page is None or page.is_closed():
                return
            self._seen(page.url)
            for qid in (self.login_q, self.code_q):
                link = str((self.channel.answer_of(qid) or {}).get("link") or "") if qid else ""
                if link and link not in self._links:
                    self._links.add(link)
                    await self._open_link(link, qid)
            try:
                html, at = await page.content(), page.url
                text = await page.evaluate("() => document.body ? document.body.innerText : ''")
            except Exception:  # mid-navigation
                clear = 0
                await asyncio.sleep(1)
                continue
            kinds = login_kinds(html, at)
            mail = bool(CHECK_EMAIL.search(text or ""))
            if ("code" in kinds or mail) and not self.code_q:
                what = "a sign-in link sent by email" if mail else "a one-time code"
                q = self.channel.ask(
                    "code_needed",
                    f"The app wants {what}. Type the code in the window yourself, or paste the sign-in link "
                    "here: it opens only on the app's own site.",
                    host=self.host, via="link" if mail else "code", live_view_url=self.live_url,
                )  # fmt: skip
                self.code_q = q.id
            if not kinds and not mail:
                clear += 1
                if clear >= 2:
                    await self._logged_in()
                    return
            else:
                clear = 0
            await asyncio.sleep(1)
        for qid in (self.login_q, self.code_q):
            if qid:
                self.channel.close(qid, "gave_up")
        self.fail(
            "Nobody logged in within 15 minutes, so I stopped. Start again when you're ready.", "no_login"
        )

    async def _open_link(self, link: str, qid: str) -> None:
        page = self.browser.page
        try:
            target = check_pasted_link(link, self.url, self.login_hosts)
            if page is not None:
                await page.goto(target, wait_until="domcontentloaded")
        except LinkRefusedError:
            self.channel.emit("progress", "That link isn't on the app's own site, so I didn't open it.",
                              stage="login")  # fmt: skip
        except Exception:
            log.info("pasted link didn't open", exc_info=True)

    async def _logged_in(self) -> None:
        for qid in (self.login_q, self.code_q):
            if qid:
                self.channel.close(qid, "done")
        self.logged_in = True
        self.browser.watch_live(False)
        await self._save_login()
        self.progress("explore", "You're in. Finding the steps")

    async def _save_login(self) -> None:
        with contextlib.suppress(Exception):
            self.vault.save(self.host, await self.browser.state())

    # ---------------------------------------------------------------- the agent's questions
    def _ask(self, question: str, confirm: bool, options: list[dict[str, str]] | None = None) -> int:
        if options:  # a page still loading: wait longer, try again or stop
            q = self.channel.ask(
                "stuck", question, options, title="Still loading", live_view_url=self.live_url
            )
        elif confirm:
            name = (re.findall(r"[\"“]([^\"”]+)[\"”]", question) or ["it"])[0]
            q = self.channel.ask("risky_action", question, RISKY_OPTIONS, title=f'Press "{name}"?',
                                 live_view_url=self.live_url)  # fmt: skip
        else:
            q = self.channel.ask(
                "stuck", question, STUCK_OPTIONS, title="I'm stuck", live_view_url=self.live_url
            )
        self.qid = q.id
        self.browser.watch_live(True)
        # the plugin: the answer may need the window; the local app's card is answered on its own page
        if self.in_chat:
            asyncio.ensure_future(self._front())
        return q.seq

    async def _front(self) -> None:
        """The window to the front, once per window: never pulled forward again while the person uses it."""
        if await self.browser.front():
            notify.front(self.browser.pid())

    def _keep(self, p: Pending | None) -> None:
        self.pending = p
        (self.folder / "pending.json").write_text(json.dumps(p.__dict__ if p else None))

    async def wait_for_person(self, timeout_s: float = 120) -> str:
        """Wait for the person (the login, or an answer to the agent's question) up to ``timeout_s``."""
        end = self.clock() + timeout_s
        while self.clock() < end:
            if self.stage == "failed":
                return "The run stopped: " + self._failed_text()
            if not self.logged_in:
                await asyncio.sleep(1)
                continue
            if self.login_q and not self.qid:
                self.login_q = ""
                return await self._inside()
            if not self.qid:
                return "Nothing is waiting for the person. Carry on."
            answer = self.channel.answer_of(self.qid)
            if answer is not None:
                return await self._settle(answer)
            return (
                self.ask_text()
            )  # a question is the person's to answer in the chat: nothing to wait for here
        if not self.logged_in:
            return (
                "Still on the login. Ask the person whether they're in; if they pasted an emailed sign-in link, "
                "pass it with answer(choice='link', link=...). Then call wait_for_person again."
            )
        return "Still waiting for the person. Tell them what you need, then call wait_for_person again."

    def ask_text(self) -> str:
        """The open question, for Claude to put to the person in the chat."""
        q = self.channel.find(self.qid) if self.qid else None
        if q is None:
            return "Nothing is waiting for the person. Carry on."
        choices = "; ".join(f"{o['label']} (choice='{o['value']}')" for o in q.options)
        extra = (
            " For 'Tell me', pass their words in text."
            if any(o["value"] == "text" for o in q.options)
            else ""
        )
        return (
            f"Ask the person now, in the chat: {q.text}\nTheir choices: {choices}.{extra}\n"
            "Then pass their answer with answer(choice=...). Don't use a browser tool before that."
        )

    def _failed_text(self) -> str:
        last = [e for e in self.channel.history() if e.kind == "failed"]
        return last[-1].text if last else "see status"

    async def answer(self, qid: str, value: str, text: str = "", link: str = "") -> str:
        """The person's answer, given in the chat (the first answer to a question counts)."""
        body: dict[str, Any] = {"value": value}
        if text:
            body["text"] = text
        if link:
            body["link"] = link
        target = qid or self.qid or self.code_q or self.login_q
        if not target:
            return "Nothing is waiting for an answer."
        self.channel.answer(target, body, "chat")
        if target in (self.login_q, self.code_q):
            return "Opening the sign-in link in the window. Call wait_for_person until they're in."
        return await self.wait_for_person(30)

    async def _settle(self, answer: dict[str, Any]) -> str:
        assert self.ex is not None
        p = self.pending
        self.qid = ""
        value = str(answer.get("value") or "")
        if p is None:
            self.browser.watch_live(False)
            return "The person answered; nothing was waiting. Carry on."
        if self.showing:  # the person pressed Done after showing the step
            self.showing = False
            told = await self._take_shown()
        elif p.kind == "confirm" and value == "skip":
            told = "The person said skip: don't do this step. Carry on without it, or finish."
        elif p.kind == "stuck" and value == "show":
            await self._show()
            return (
                'Tell the person: "Do it in the browser window now; your clicks are kept as steps. Tell me when '
                "you're done.\" When they say so, call answer(choice='done')."
            )
        else:
            if p.kind == "stuck" and value == "text" and not answer.get("text"):
                answer = {"value": "text", "text": "(no words given)"}
            told = await self.ex.settle(p, answer)
        self.ex.pending = None
        self._keep(None)
        self.browser.watch_live(False)
        look = await self.ex._look()
        return f"{told}\n\nThe page now:\n{look['content'][0]['text']}"

    async def _show(self) -> None:
        """Show me: the person does the step in the window; their clicks are kept as steps (never what they
        type)."""
        page = self.browser.page
        assert page is not None
        await page.evaluate(
            "() => { sessionStorage.setItem('__wtShow', '1'); sessionStorage.removeItem('__wtClicks') }"
        )
        self.showing = True
        q = self.channel.ask("stuck", "Do it in the browser window now (your clicks are kept as steps), then say done.",
                             DONE_OPTIONS, title="Show me", live_view_url=self.live_url)  # fmt: skip
        self.qid = q.id
        await self._front()

    async def _take_shown(self) -> str:
        assert self.ex is not None and self.browser.page is not None
        page = self.browser.page
        got = await page.evaluate(
            "() => { const c = JSON.parse(sessionStorage.getItem('__wtClicks') || '[]');"
            " sessionStorage.removeItem('__wtShow'); sessionStorage.removeItem('__wtClicks'); return c }"
        )
        saved = []
        why = self.pending.question[:80] if self.pending else "As shown"
        for c in got if isinstance(got, list) else []:
            if not c.get("name"):
                continue
            name = str(c["name"])
            verb = name.split()[0].lower() in ("open", "go", "view", "show", "see")
            why = f"Open {name}" if c["role"] == "link" and not verb else name
            step = Step(n=len(self.ex.found.steps) + 1, action="click", why=why[:120],
                        url=str(c.get("url") or page.url), role=str(c["role"]), name=name)  # fmt: skip
            self.ex.found.steps.append(step)
            saved.append(step)
        if saved:
            await pg.still(page, self.folder / f"stills/{saved[-1].n:02d}.jpg")
            saved[-1].still = f"stills/{saved[-1].n:02d}.jpg"
        self.ex.found.save(self.folder / "steps.json")
        if not saved:
            return f"The person said they did it ({why}), but no click was seen. Look again and carry on."
        rows = ", ".join(f"step {s.n} ({s.why})" for s in saved)
        return f"The person showed it in the window: saved as {rows}. Carry on from here."

    # ---------------------------------------------------------------- the agent's tools
    def tool_names(self) -> list[str]:
        assert self.ex is not None
        return [t.name for t in self.ex.tools()]

    async def tool(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        """Run one of the core's browser tools (its rules are in the tool), the browser watched: a browser
        that crashed or stops answering is started again on the saved login and the run goes on from its last
        saved step."""
        if not self.logged_in:
            return {
                "content": [{"type": "text", "text": "Not logged in yet: call wait_for_person."}],
                "is_error": True,
            }
        if self.qid:
            return {
                "content": [{"type": "text", "text": f"{LOCAL_WAITING}\n{self.ask_text()}"}],
                "is_error": True,
            }
        if not self.browser.alive():
            return await self._recover()
        assert self.ex is not None
        handler = {t.name: t.handler for t in self.ex.tools()}.get(name)
        if handler is None:
            return {"content": [{"type": "text", "text": f"No tool {name!r}."}], "is_error": True}
        try:
            res = await guard.watched(self.ex.page, handler(args), browser=self.browser.browser)
        except guard.BrowserTimeoutError:
            return await self._recover()
        except Exception as e:
            if not self.browser.alive():
                return await self._recover()
            return {"content": [{"type": "text", "text": f"That didn't work: {type(e).__name__}. Look again."}],
                    "is_error": True}  # fmt: skip
        for c in res.get("content", []):  # here the question goes to the chat, through Claude
            if c.get("type") == "text" and c.get("text") == WAITING:
                c["text"] = self.ask_text()
        n = len(self.ex.found.steps)
        if name not in ("look", "finish", "give_up", "ask_person"):
            self.progress("explore", f"Finding the steps: {n} so far", step=n)
        if name == "finish" and self.ex.finished:
            self.progress("explore", f"Found {len(self.ex.found.kept())} steps", step=n)
        return res

    async def _recover(self) -> dict[str, Any]:
        """The browser crashed or stopped answering: start it again on the saved login, at the last saved
        step's page; the steps found so far are kept."""
        assert self.ex is not None
        self.channel.emit("browser_crashed", "The browser stopped. I'm starting it again where we were.",
                          reason="crashed")  # fmt: skip
        await self.browser.close_window()
        page = await self.browser.open_window(self.vault.load(self.host))
        await page.add_init_script(PERSON_CLICKS)
        guard.with_timeouts(page)
        steps = self.ex.found.steps
        at = steps[-1].url if steps else self.url
        try:
            await page.goto(at, wait_until="domcontentloaded")
            await pg.settle(page)
        except Exception:
            return {"content": [{"type": "text", "text": self.fail("The browser didn't come back.", "crashed")}],
                    "is_error": True}  # fmt: skip
        self.ex.page = page
        if login_kinds(await page.content(), page.url):
            self.logged_in = False
            self._ask_login()
            msg = "The browser restarted and the app wants the login again: call wait_for_person."
            return {"content": [{"type": "text", "text": msg}], "is_error": True}
        look = await self.ex._look()
        kept = ", ".join(f"{s.n} ({s.why})" for s in steps) or "none yet"
        msg = (f"The browser stopped and was started again; the steps saved so far are kept ({kept}). You're on "
               f"the last saved step's page. Carry on from here.\n\n{look['content'][0]['text']}")  # fmt: skip
        return {"content": [{"type": "text", "text": msg}]}

    # ---------------------------------------------------------------- the take, the script, the film
    async def record_take(self) -> str:
        """Replay the found steps in a fresh recorded browser (no login screen in it)."""
        steps = Steps.load(self.folder / "steps.json")
        kept = steps.kept()
        if not kept:
            return "No steps to record: finish the exploring with chapters first."
        for s in steps.steps:  # a risky press already made while exploring is only pointed at
            if s.risky and s.approved:
                s.approved = False
        steps.save(self.folder / "steps.json")
        await self.browser.close_window()
        self.progress("take", "Recording the steps", left_s=8 + 5 * len(kept))
        take.prepare(self.folder)
        state = self.vault.load(self.host)
        raw_dir = self.folder / "raw"
        browser, context, page = await self.browser.open_take(state, raw_dir)
        checks: list[dict[str, Any]] = []
        try:
            run = take.record(
                page, steps, self.folder, say=log.info, size=(TAKE["width"], TAKE["height"]), checks=checks
            )
            mark_end, events = await guard.watched(page, run, browser=browser)
        except take.SlowPageError as e:
            return f"A page didn't finish loading in the take ({e}). Try record_take again."
        except take.TakeError as e:
            return self.fail(str(e), "error")
        finally:
            await context.close()
            video = Path(await page.video.path()) if page.video else None
            await browser.close()
        take.keep(self.folder, events, mark_end, checks)
        if video is None:
            return self.fail("The take wasn't recorded.", "error")
        raw = self.folder / "recording.webm"
        shutil.move(str(video), raw)
        shutil.rmtree(raw_dir, ignore_errors=True)
        try:
            take.cut(raw, self.folder)
        except take.TakeError as e:
            return self.fail(str(e), "error")
        if problems := take.final_check(self.folder, steps):
            return (
                "The take ended on a page still loading: " + "; ".join(problems) + ". Call record_take again."
            )
        events_json = json.loads((self.folder / "events.json").read_text())
        return recorded(events_json[-1]["t"])

    def script_windows(self) -> dict[str, Any]:
        steps = Steps.load(self.folder / "steps.json")
        events = json.loads((self.folder / "events.json").read_text())
        wins = windows(steps, events)
        return {
            "instructions": prompts.SCRIPT,
            "brief": brief(steps, wins, LEAST_WORDS),
            "schema": SCRIPT_SCHEMA,
            "budgets": {str(w.step): w.units(SECONDS_PER_WORD, LEAST_WORDS) for w in wins},
        }

    def fit_script(self, d: dict[str, Any]) -> dict[str, Any]:
        """Check the script the agent wrote (the same shape as the hosted script) and keep it."""
        steps = Steps.load(self.folder / "steps.json")
        events = json.loads((self.folder / "events.json").read_text())
        wins = {w.step: w for w in windows(steps, events)}
        missing = [k for k in SCRIPT_SCHEMA["required"] if k not in d]
        if missing:
            return {"ok": False, "problems": [f"missing: {', '.join(missing)}"]}
        lines = {int(x["step"]): str(x["line"]) for x in d["steps"]}
        problems = []
        if sorted(lines) != sorted(wins):
            problems.append(f"the lines cover steps {sorted(lines)}, not {sorted(wins)}")
        for n, line in lines.items():
            room = wins[n].units(SECONDS_PER_WORD, LEAST_WORDS) if n in wins else 0
            if n in wins and len(line.split()) > room:
                problems.append(f"step {n}'s line has {len(line.split())} words; it fits {room}")
        for n, others in crossed(lines, steps).items():
            problems.append(f"step {n}'s line names step {', '.join(map(str, others))}'s action")
        script = Script(
            tag=d["tag"], headline=d["headline"], highlight=d.get("highlight") or None,
            subhead=d.get("subhead") or None, intro=d["intro"], steps=lines, closer_headline=d["closer_headline"],
            closer_subhead=d.get("closer_subhead") or None, closer=d["closer"],
        )  # fmt: skip
        (self.folder / "script.json").write_text(json.dumps(script.__dict__, indent=2, ensure_ascii=False))
        return {
            "ok": not problems,
            "problems": problems,
            "words": {n: len(words(t)) for n, t in lines.items()},
        }

    async def make_video(self) -> str:
        """Voice every line (sped up a little or held when it runs long), plan the film and make it."""
        d = json.loads((self.folder / "script.json").read_text())
        d["steps"] = {int(k): v for k, v in d["steps"].items()}
        script = Script(**d)
        steps = Steps.load(self.folder / "steps.json")
        events = json.loads((self.folder / "events.json").read_text())
        wins = windows(steps, events)
        n_lines = len(script.steps) + 2
        made_from = self.clock()
        self.progress("voice", "Recording the voice-over", left_s=4 * n_lines + 10 + events[-1]["t"])
        from .keys import Settings

        name = self.voice_name or Settings(self.home).voice() or "system"
        try:
            tts = voice.make(name, self.home)
        except RuntimeError as e:
            return self.fail(str(e), "error")
        hint = getattr(tts, "hint", "")
        if hint:
            self.progress("voice", hint)
        narrator = SimpleNamespace(voice_id=tts.voice, model=tts.model)
        said_ = await asyncio.to_thread(speak, script, wins, tts, narrator, self.folder)
        plan = place(script, steps, events, said_.lengths, said_.holds, loads=self._loads(events)).as_json()
        for ln in plan["lines"]:
            ln["audio"], ln["speed"] = f"vo/{ln['id']}.mp3", said_.speeds.get(ln["id"], 1.0)
        (self.folder / "plan.json").write_text(json.dumps(plan, indent=2, ensure_ascii=False))
        length = film.length(plan)
        self.progress("film", "Putting the video together", left_s=10 + 1.2 * length)
        try:
            out = await asyncio.to_thread(film.render, self.folder, self.folder / "video.mp4")
        except Exception:
            log.warning("the film wasn't made", exc_info=True)
            return self.fail("The video couldn't be put together. Check that ffmpeg is installed.", "render")
        self.video = out
        self.stage = "done"
        self.save_state()
        self.channel.emit("done", "Your walkthrough video is ready.", length_s=round(length, 1),
                          size_mb=round(out.stat().st_size / 1e6, 1))  # fmt: skip
        took = round(self.clock() - made_from)
        return f"Done: {out} ({round(length, 1)} s; made in {took} s)." + (f" {hint}" if hint else "")

    def status(self) -> dict[str, Any]:
        open_q = [
            {"id": e.id, "kind": e.kind, "text": e.text, "options": e.options} for e in self.channel.pending()
        ]
        steps = self.ex.found.steps if self.ex else []
        return {
            "stage": self.stage,
            "logged_in": self.logged_in,
            "waiting_for_person": open_q,
            "steps": [{"n": s.n, "why": s.why, "risky": s.risky} for s in steps],
            "folder": str(self.folder),
            "video": str(self.video) if self.video else None,
            "page": self.live_url,
        }


__all__ = ["DONE_OPTIONS", "RISKY_OPTIONS", "STUCK_OPTIONS", "Run"]
