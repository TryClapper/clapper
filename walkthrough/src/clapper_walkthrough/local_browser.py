"""The browser on the person's own machine: Playwright's Chromium.

- **The window** (``open_window``): a normal, visible window the person logs into themselves and watches the
  agent work in. It starts from the app's saved login when there is one (:mod:`.vault`).
- **The take** (``open_take``): a fresh browser from the saved login (never the login screens), at 1920x1080,
  with Playwright recording it (the reference video). Headless by default.

A window nobody can see (``headless_window``, tests) is shown on the local page by a screenshot every second.
A visible window is never screenshotted: the person is looking at it, and a Playwright screenshot restyles the
page each time (it hides the caret and animations), so the window flickered while they logged in.
"""

from __future__ import annotations

import asyncio
import contextlib
from pathlib import Path
from typing import Any

from playwright.async_api import Browser, BrowserContext, Page, Playwright, async_playwright

WINDOW = {"width": 1280, "height": 800}
TAKE = {"width": 1920, "height": 1080}


class LocalBrowser:
    def __init__(self, *, headless_window: bool = False, headless_take: bool = True) -> None:
        self.headless_window = headless_window
        self.headless_take = headless_take
        self.pw: Playwright | None = None
        self.browser: Browser | None = None
        self.context: BrowserContext | None = None
        self.page: Page | None = None
        self.live: bytes = b""
        self.live_path: Path | None = None
        """where the live view is written for the local page (its own process)"""
        self._live_task: asyncio.Task[None] | None = None
        self._fronted: Page | None = None

    async def _pw(self) -> Playwright:
        if self.pw is None:
            self.pw = await async_playwright().start()
        return self.pw

    async def open_window(self, state: dict[str, Any] | None) -> Page:
        pw = await self._pw()
        self.browser = await pw.chromium.launch(
            headless=self.headless_window, args=["--window-size=1300,900"]
        )
        self.context = await self.browser.new_context(viewport=WINDOW, storage_state=state)  # type: ignore[arg-type]
        self.page = await self.context.new_page()
        return self.page

    def alive(self) -> bool:
        return bool(
            self.browser is not None
            and self.browser.is_connected()
            and self.page
            and not self.page.is_closed()
        )

    def pid(self) -> int | None:
        """The window's browser process (to bring it to the front), when Playwright exposes it."""
        try:
            proc = self.browser._impl_obj._connection._transport._proc  # type: ignore[union-attr]
            return int(proc.pid)
        except Exception:
            return None

    async def state(self) -> dict[str, Any]:
        """The window's logged-in state (cookies, local storage): what the vault keeps."""
        assert self.context is not None
        got: dict[str, Any] = await self.context.storage_state()
        return got

    async def front(self) -> bool:
        """Bring the window to the front, once per window (never again while the person is using it)."""
        if self.page is None or self._fronted is self.page:
            return False
        self._fronted = self.page
        with contextlib.suppress(Exception):
            await self.page.bring_to_front()
        return True

    def watch_live(self, on: bool) -> None:
        """Keep a fresh screenshot of a hidden window (the local page's live view) while ``on``; never of a
        visible one."""
        if on and not self.headless_window:
            return
        if on and self._live_task is None:
            self._live_task = asyncio.ensure_future(self._shoot())
        elif not on and self._live_task is not None:
            self._live_task.cancel()
            self._live_task = None

    async def _shoot(self) -> None:
        while True:
            with contextlib.suppress(Exception):
                if self.page is not None and not self.page.is_closed():
                    self.live = await self.page.screenshot(type="jpeg", quality=60)
                    if self.live_path is not None:
                        tmp = self.live_path.with_suffix(".tmp")
                        tmp.write_bytes(self.live)
                        tmp.replace(self.live_path)
            await asyncio.sleep(1.0)

    async def close_window(self) -> None:
        self.watch_live(False)
        with contextlib.suppress(Exception):
            if self.browser is not None:
                await self.browser.close()
        self.browser = self.context = self.page = None

    async def open_take(
        self, state: dict[str, Any] | None, video_dir: Path
    ) -> tuple[Browser, BrowserContext, Page]:
        """A fresh, recorded browser on the saved login (no login screen in it)."""
        pw = await self._pw()
        browser = await pw.chromium.launch(headless=self.headless_take)
        context = await browser.new_context(
            viewport=TAKE, record_video_dir=str(video_dir), record_video_size=TAKE,
            storage_state=state,  # type: ignore[arg-type]
        )  # fmt: skip
        return browser, context, await context.new_page()

    async def stop(self) -> None:
        await self.close_window()
        if self.pw is not None:
            with contextlib.suppress(Exception):
                await self.pw.stop()
            self.pw = None
