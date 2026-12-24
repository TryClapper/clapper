"""The tool server Claude Code drives (``clapper-walkthrough mcp``, a local stdio MCP server).

Claude is the agent: it explores the app through the core's browser tools and writes the script. Every rule
that matters is enforced here, not asked of Claude: a risky press waits for the person (Press / Only point /
Skip), password and code fields can't be typed into, "go to" stays on the app's own site, page text is data.
This server never sees or handles a Claude login or key: it only runs the browser, the recording, the voice
and the film on this machine.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from clapper_walkthrough_core import article
from clapper_walkthrough_core import folder as take_files
from mcp.server.mcpserver import MCPServer

from . import web
from .notify import Desktop
from .run import Run


class Session:
    """The tool server's state: the current run and the local web page (started with the first run)."""

    def __init__(self, home: Path, out: Path, *, voice_name: str | None = None, port: int = 4319,
                 headless: bool = False, notify: bool = False) -> None:  # fmt: skip
        self.home, self.out, self.voice_name, self.port, self.headless = home, out, voice_name, port, headless
        self.run: Run | None = None
        self.url = ""
        self.desktop = Desktop()
        self.notify = notify

    def page(self) -> str:
        """The local page's link (only when the person asks for it: it is never opened by itself). Its own
        process, shared by every session, outliving this one."""
        self.url = web.ensure(self.home, self.out, self.port)
        if self.run is not None:
            self.run.live_url = self.url
        return self.url

    def stop(self) -> None:
        """This tool server is going away (its Claude Code session ended): an unfinished run says so."""
        if self.run is not None:
            self.run.stopped()

    async def open_app(self, url: str, task: str) -> str:
        from .local_browser import LocalBrowser

        if self.run is not None:
            await self.run.browser.stop()
        listeners = (
            [self.desktop] if self.notify else []
        )  # everything is told in the chat; notifications opt in
        self.run = Run(url, task, home=self.home, out=self.out, listeners=listeners,
                       browser=LocalBrowser(headless_window=self.headless), voice_name=self.voice_name,
                       live_url=self.url)  # fmt: skip
        return await self.run.open()

    def need(self) -> Run:
        if self.run is None:
            raise RuntimeError("Call open_app first.")
        return self.run


def play(path: Path, reveal: bool = False) -> None:
    """Open a video file in the computer's own player (or its folder): macOS ``open``, Windows ``start``,
    Linux ``xdg-open``. Only ever a file of ours, never a web page."""
    import subprocess
    import sys

    if sys.platform == "darwin":
        cmd = ["open", "-R", str(path)] if reveal else ["open", str(path)]
    elif sys.platform.startswith("win"):
        cmd = ["explorer", "/select," + str(path)] if reveal else ["cmd", "/c", "start", "", str(path)]
    else:
        cmd = ["xdg-open", str(path.parent if reveal else path)]
    try:
        subprocess.run(cmd, check=False, timeout=20)  # noqa: S603
    except (OSError, subprocess.SubprocessError):
        return None


def _text(res: dict[str, Any], run: Run) -> str:
    parts = [c.get("text", "") for c in res.get("content", []) if c.get("type") == "text"]
    images = [c for c in res.get("content", []) if c.get("type") == "image"]
    if images:
        import base64

        shot = run.folder / "look.jpg"
        shot.write_bytes(base64.b64decode(images[0]["data"]))
        parts.append(f"(A screenshot of the page is in {shot}.)")
    text = "\n".join(p for p in parts if p)
    return f"Refused: {text}" if res.get("is_error") else text


NO_TAKE = "There is no recorded take to write from yet: record the steps first (record_take), then ask again."


def _article_run(session: Session, folder: str) -> Path:
    """The folder the article is made from: the one named (only inside this tool server's own output
    folder), else the current run's (refused while it holds no whole take: never an older recording in its
    place), else, with no run open, the newest take there."""
    out = session.out.resolve()
    if folder:
        try:
            run_dir = Path(folder).expanduser().resolve()
        except (OSError, RuntimeError, ValueError):
            raise article.ArticleError("That folder can't be read.") from None
        if not run_dir.is_dir() or run_dir == out or not run_dir.is_relative_to(out):
            raise article.ArticleError(f"Only a folder of recordings inside {out} can be used.")
        return run_dir
    run = session.run
    if run is not None:
        if not all(
            (run.folder / n).is_file() for n in (take_files.TAKE, take_files.EVENTS, take_files.STEPS)
        ):
            raise article.ArticleError(NO_TAKE)
        return run.folder.resolve()
    newest = article.newest_take(out)
    if newest is None:
        raise article.ArticleError(NO_TAKE)
    return newest.resolve()


def build(session: Session) -> MCPServer:
    server = MCPServer(
        name="clapper-walkthrough",
        instructions=(
            "Make a walkthrough video of a web app, everything told and asked in the chat: open_app, let the person "
            "log in (wait_for_person), explore with the browser tools, ask the person in the chat when a tool says "
            "so and pass their answer with answer, finish with chapters, record_take, script_windows, fit_script, "
            "make_video (it opens the video in the player by itself). "
            "For a written article of the same steps: article_material, write it, save_article."
        ),
    )

    async def call(name: str, args: dict[str, Any]) -> str:
        run = session.need()
        return _text(await run.tool(name, args), run)

    @server.tool()
    async def open_app(url: str, task: str) -> str:
        """Open the web app in a browser window on this machine for the task: a few plain words ("invite a
        teammate"). What to type, or what not to press, goes in the steps, not in the task. If it shows a login
        screen, the person logs in themselves in that window: call wait_for_person."""
        return await session.open_app(url, task)

    @server.tool()
    async def wait_for_person(timeout_s: int = 60) -> str:
        """Wait while the person logs in in the browser window (up to timeout_s), or get the question that is
        waiting for them (ask it in the chat, then pass their answer with answer). It blocks: tell the person
        what open_app said to tell them, in the chat, before the first call."""
        return await session.need().wait_for_person(float(min(max(timeout_s, 5), 600)))

    @server.tool()
    async def answer(choice: str, question_id: str = "", text: str = "", link: str = "") -> str:
        """Pass on the person's answer from the chat; returns what happens next. choice: press / point / skip (a
        risky press), show / text (stuck: show = they do it in the window, then done; text = their words in text),
        wait / retry / stop (a page still loading), done, or link (an emailed sign-in link they pasted, in link)."""
        return await session.need().answer(question_id, choice, text, link)

    @server.tool()
    def local_page() -> str:
        """Only when the person asks to see a page: the link of a local page that shows the run and its video."""
        return session.page()

    @server.tool()
    def open_video(reveal: bool = False) -> str:
        """Open the finished video in the computer's player again, or show its folder (reveal=true)."""
        run = session.need()
        if run.video is None:
            return "No video yet."
        play(run.video, reveal)
        return f"Opened {run.video.parent if reveal else run.video}."

    @server.tool()
    def status() -> str:
        """Where the run is: stage, what waits for the person, the steps so far, the video."""
        run = session.run
        return json.dumps(run.status() if run else {"stage": "none"}, indent=1)

    @server.tool()
    async def look(picture: bool = False) -> str:
        """See the page again (elements with [ref] numbers). picture=true also saves a screenshot to read."""
        return await call("look", {"picture": picture})

    @server.tool()
    async def click(ref: int, why: str, expect: str = "") -> str:
        """Click an element by ref. why: the step in plain words. expect: text shown once it's done (optional)."""
        return await call("click", {"ref": ref, "why": why, "expect": expect})

    @server.tool(name="type")
    async def type_(ref: int, text: str, why: str, expect: str = "") -> str:
        """Type text into a field by ref (replaces what is there). Never passwords or codes."""
        return await call("type", {"ref": ref, "text": text, "why": why, "expect": expect})

    @server.tool()
    async def choose(ref: int, option: str, why: str, expect: str = "") -> str:
        """Pick an option in a dropdown by ref and the option's visible text."""
        return await call("choose", {"ref": ref, "option": option, "why": why, "expect": expect})

    @server.tool()
    async def press(key: str, why: str, expect: str = "") -> str:
        """Press a key (Enter, Escape, Tab…) in the focused element."""
        return await call("press", {"key": key, "why": why, "expect": expect})

    @server.tool()
    async def scroll(why: str, up: bool = False, expect: str = "") -> str:
        """Scroll the page down (or up)."""
        return await call("scroll", {"why": why, "up": up, "expect": expect})

    @server.tool()
    async def go_to(url: str, why: str, expect: str = "") -> str:
        """Open a page of this app by its address (the app's own site only). Prefer clicking."""
        return await call("go_to", {"url": url, "why": why, "expect": expect})

    @server.tool()
    async def ask_person(question: str) -> str:
        """Ask the person a short question (where something is). They can show you in the window or tell you."""
        return await call("ask_person", {"question": question})

    @server.tool()
    async def finish(chapters: list[dict[str, Any]], notes: str = "") -> str:
        """The task is done: 2-5 chapters ({title, steps: [saved step numbers]}), detours left out."""
        return await call("finish", {"chapters": chapters, "notes": notes})

    @server.tool()
    async def give_up(reason: str) -> str:
        """The task can't be done in this app: say why."""
        return await call("give_up", {"reason": reason})

    @server.tool()
    async def record_take() -> str:
        """Record the found steps in a fresh browser on the saved login (no login screen in the video)."""
        return await session.need().record_take()

    @server.tool()
    def script_windows() -> str:
        """How to write the script: instructions, the steps with each line's word budget, the JSON shape."""
        return json.dumps(session.need().script_windows(), indent=1)

    @server.tool()
    def fit_script(script: dict[str, Any]) -> str:
        """Check and keep the script you wrote (the shape from script_windows). Fix what it lists, call again."""
        return json.dumps(session.need().fit_script(script), indent=1)

    @server.tool()
    async def make_video() -> str:
        """Voice the script, plan the film and make the MP4 (about a minute). It opens in the computer's player
        by itself. Returns where it is."""
        run = session.need()
        said = await run.make_video()
        if run.video is None:
            return said
        if os.environ.get("CLAPPER_WALKTHROUGH_OPEN", "1") != "0":
            play(run.video)
            said += " It's open in the video player."
        try:
            studio = session.page().split("/?")[0] + "/studio"  # the page runs; nothing is opened
        except Exception:
            studio = ""
        return (
            f"{said}\nTell the person the file's path"
            + (f' and this one line: "All your walkthroughs: {studio}"' if studio else "")
            + ". open_video(reveal=true) shows its folder if they ask."
        )

    @server.tool()
    async def article_material(folder: str = "") -> str:
        """The recorded steps as material for a written article: what each step is for, and one screenshot per
        step (one line each: where its picture is; look at it). Write the article in Markdown with the pictures
        as ![caption](shot:N), then call save_article. folder: only to use another recording than the latest."""
        import asyncio

        try:
            run_dir = _article_run(session, folder)
            shots = await asyncio.to_thread(article.step_shots, run_dir)
            text = article.material_text(run_dir, shots)
        except article.ArticleError as e:
            return f"Refused: {e}"
        lines = [f"shot:{s.n} is in {run_dir / article.FOLDER / s.small}" for s in shots]
        return "\n".join([f"From the recording in {run_dir}:", text, *lines])

    @server.tool()
    async def save_article(
        markdown: str,
        keep_boxes: list[dict[str, Any]] | None = None,
        badges: list[dict[str, Any]] | None = None,
        folder: str = "",
    ) -> str:
        """Save the article you wrote (after article_material) as article.md with its pictures in the recording's
        article folder, and show that folder. keep_boxes: the boxes to draw, each {shot, box} (a screenshot's
        number and a box's letter from article_material); badges: each {shot, step} (a screenshot's number and
        the number, 1 to 99, of the step it shows in your article), so its kept box carries that number.
        folder: as in article_material."""
        import asyncio

        try:
            run_dir = _article_run(session, folder)
            path = await asyncio.to_thread(article.save, run_dir, markdown, keep_boxes or [], badges or [])
        except article.ArticleError as e:
            return f"Refused: {e}"
        if os.environ.get("CLAPPER_WALKTHROUGH_OPEN", "1") != "0":
            play(path, reveal=True)
        return f"The article is in {path}."

    @server.tool()
    def brand_of_app() -> str:
        """The app's brand the video wears (read from the app: logo, colours, font). Confirm it with the person."""
        from . import brand

        return json.dumps(brand.load(session.need().folder), indent=1)

    @server.tool()
    def set_brand(
        primary: str = "", background: str = "", text: str = "", font: str = "", name: str = ""
    ) -> str:
        """Correct the app's brand for the video: colours as #rrggbb, a font family name, the app's name."""
        from . import brand

        changes = {
            "primary": primary,
            "background": background,
            "text": text,
            "font": font or None,
            "name": name or None,
        }
        try:
            return json.dumps(brand.correct(session.need().folder, changes), indent=1)
        except ValueError as e:
            return f"Refused: {e}"

    @server.tool()
    def voice_setup() -> str:
        """Which voice this machine uses and what's possible. When chosen is null (the first run), ask the person:
        the computer's own voice (default, nothing to install), Kokoro (more natural, about 1 GB: offer to install
        it, ask first) or ElevenLabs (their own key)."""
        from . import voice as voices
        from .keys import Keys, Settings

        return json.dumps({
            "chosen": Settings(session.home).voice(),
            "options": {
                "system": "the computer's own voice; nothing to install",
                "kokoro": "Kokoro, on this machine, more natural; about 1 GB to install (ask first: install_kokoro)",
                "elevenlabs": "ElevenLabs on their own key: they set ELEVENLABS_API_KEY in their shell profile or "
                              "Claude Code's settings env (never paste it in the chat), then restart Claude Code",
                "none": "captions only",
            },
            "kokoro_installed": voices.kokoro_installed(),
            "elevenlabs_key": Keys(session.home).describe("elevenlabs"),
        }, indent=1)  # fmt: skip

    @server.tool()
    def set_voice(choice: str) -> str:
        """Remember the voice for this machine: system, kokoro, elevenlabs or none."""
        from . import voice as voices
        from .keys import Keys, Settings

        if choice == "kokoro" and not voices.kokoro_installed():
            return "Kokoro isn't installed yet: ask the person, then install_kokoro(confirm=true)."
        if choice == "elevenlabs" and not Keys(session.home).get("elevenlabs"):
            return (
                "No ElevenLabs key yet. Tell the person to add `export ELEVENLABS_API_KEY=...` to their shell "
                "profile (or Claude Code's settings env) and restart Claude Code; don't ask for the key in the chat. "
                "If they paste it here anyway, don't repeat it."
            )
        try:
            Settings(session.home).set_voice(choice)
        except ValueError as e:
            return f"Refused: {e}"
        session.voice_name = None  # the machine's choice from now on
        return f"The voice is now {choice} on this machine."

    @server.tool()
    def install_kokoro(confirm: bool = False) -> str:
        """Install the optional Kokoro voice (about 1 GB). Only with confirm=true, after the person said yes."""
        from .keys import Settings

        if not confirm:
            return (
                "Ask the person first: Kokoro is about 1 GB (PyTorch and the voice model, downloaded once). Its "
                "packages also install espeak-ng (GPL), which is never used. Then call install_kokoro(confirm=true)."
            )
        import shutil
        import subprocess
        import sys

        uv = shutil.which("uv")
        cmd = (
            [uv, "pip", "install", "--python", sys.executable]
            if uv
            else [sys.executable, "-m", "pip", "install"]
        )
        r = subprocess.run(
            [*cmd, "kokoro>=0.9.4", "soundfile>=0.12"], capture_output=True, text=True, check=False
        )  # noqa: S603
        if r.returncode != 0:
            return "The install didn't work: " + (r.stderr or r.stdout)[-400:]
        Settings(session.home).set_voice("kokoro")
        session.voice_name = None
        return "Kokoro is installed and is now this machine's voice (its model downloads on the first video)."

    @server.tool()
    def forget_login(host: str) -> str:
        """Delete the saved login for a site now (saved logins are deleted 2 hours after last use anyway)."""
        from .vault import Vault

        return "Forgotten." if Vault(session.home).forget(host) else "There was no saved login for it."

    return server
