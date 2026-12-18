"""A browser that stops answering never hangs a run.

The browser is driven over CDP (Playwright) and either side can go quiet: the browser provider's API is down,
the session died, or the page is stuck (a script that never yields, a navigation that never ends). Each gets a
limit:

- **The provider's API** (:data:`API_S`): every call times out after 30 s; a 5xx or a connection error is
  :class:`BrowserUnavailableError`. Opening a session or a saved login is retried once (:func:`retried`;
  nothing is made twice: a failed open made nothing).
- **Connecting** (:data:`CONNECT_S`, 30 s): the CDP connection to a session, retried once.
- **Each action** (:data:`ACTION_S`, 45 s): Playwright's default timeout for every click, type, wait and
  navigation on the page (``page.set_default_timeout``), and :func:`within` for calls that have none
  (``evaluate``, ``content``, ``screenshot``).
- **The watchdog** (:data:`IDLE_S`, 90 s): while a phase drives the page, :func:`watched` asks the page for
  ``1`` every :data:`PING_S`; when it hasn't answered for 90 s (a stuck page, a dead session) or the browser
  disconnects, the phase is stopped.

A provider refusing to start a browser at all because its capacity is used up is
:class:`BrowserOutOfMinutesError`: never retried (it won't help soon).

Any of these ends in :class:`BrowserTimeoutError` (or :class:`BrowserUnavailableError`,
:class:`BrowserOutOfMinutesError`); the host then lets the session go, tells the person and ends the phase.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import Awaitable, Callable, Coroutine
from typing import Any, Final

log = logging.getLogger(__name__)

API_S: Final = 30.0
CONNECT_S: Final = 30.0
ACTION_S: Final = 45.0
IDLE_S: Final = 90.0
PING_S: Final = 10.0
"""how often the watchdog asks the page for a sign of life (each ask waits at most this long)"""
RETRIES: Final = 1
"""how many times opening (a session, a context, the CDP connection) is tried again"""
RETRY_PAUSE_S: Final = 2.0


class BrowserTimeoutError(RuntimeError):
    """The browser (the session, the page) stopped responding."""


class BrowserUnavailableError(RuntimeError):
    """The browser provider's API is down (a 5xx, a connection error, a timeout)."""


class BrowserOutOfMinutesError(RuntimeError):
    """The browser provider won't start a browser: its minutes are used up or too many run at once (a 402 or
    a 429). Not retried: trying again in a moment won't help."""


async def within[T](aw: Awaitable[T], seconds: float, what: str) -> T:
    """``aw``, or :class:`BrowserTimeoutError` after ``seconds``."""
    try:
        return await asyncio.wait_for(aw, seconds)
    except TimeoutError as e:
        raise BrowserTimeoutError(f"{what}: no answer in {seconds:.0f} s") from e


async def retried[T](
    make: Callable[[], Awaitable[T]],
    what: str,
    *,
    retry_on: tuple[type[BaseException], ...] = (BrowserUnavailableError, BrowserTimeoutError),
    retries: int = RETRIES,
    pause_s: float = RETRY_PAUSE_S,
) -> T:
    """``make()``, tried again ``retries`` times when it fails with one of ``retry_on``: only for things that
    are safe to try twice (opening a session, a context, a connection)."""
    for n in range(retries + 1):
        try:
            return await make()
        except retry_on as e:
            if n >= retries:
                raise
            log.info("%s failed (%s); trying once more", what, e)
            await asyncio.sleep(pause_s)
    raise AssertionError("unreachable")


def with_timeouts(page: Any, action_s: float = ACTION_S) -> Any:
    """Every Playwright action and navigation on ``page`` gives up after ``action_s`` (Playwright's own
    default
    is 30 s for actions but none for some waits; navigations get the same limit)."""
    with contextlib.suppress(Exception):  # a stand-in page in tests has no such setters
        page.set_default_timeout(action_s * 1000)
        page.set_default_navigation_timeout(action_s * 1000)
    return page


async def connect(
    opener: Callable[[str], Awaitable[tuple[Any, Any, Any]]],
    connect_url: str,
    *,
    connect_s: float = CONNECT_S,
    retries: int = RETRIES,
    pause_s: float = RETRY_PAUSE_S,
) -> tuple[Any, Any, Any]:
    """The session's page over CDP (``opener``: connect URL -> ``(playwright, browser, page)``), within
    ``connect_s``, tried once more; then :class:`BrowserTimeoutError`. A connection that fails for another
    reason (the session ended at the provider) is the same: the browser isn't there to use."""

    async def once() -> tuple[Any, Any, Any]:
        try:
            pw, browser, page = await within(opener(connect_url), connect_s, "connecting to the browser")
        except BrowserTimeoutError:
            raise
        except Exception as e:  # refused, closed, 410 from the provider: no browser to drive
            raise BrowserTimeoutError(f"connecting to the browser: {type(e).__name__}: {e}") from e
        return pw, browser, with_timeouts(page)

    return await retried(once, "connecting to the browser", retries=retries, pause_s=pause_s)


async def watched[T](
    page: Any,
    work: Coroutine[Any, Any, T],
    *,
    idle_s: float = IDLE_S,
    ping_s: float = PING_S,
    browser: Any = None,
    clock: Callable[[], float] = time.monotonic,
) -> T:
    """Run ``work`` (a phase driving ``page``) while a watchdog checks the page still answers: no answer for
    ``idle_s``, or the browser disconnecting, stops ``work`` and raises :class:`BrowserTimeoutError`. The
    work's own errors pass through as they are."""
    task: asyncio.Task[T] = asyncio.ensure_future(work)
    gone = asyncio.Event()
    if browser is not None:
        with contextlib.suppress(Exception):
            browser.on("disconnected", lambda *_: gone.set())
    why = ""

    async def dog() -> None:
        nonlocal why
        last = clock()
        while not task.done():
            try:
                await asyncio.wait_for(gone.wait(), ping_s)
                why = "the browser disconnected"
                task.cancel()
                return
            except TimeoutError:
                pass
            if task.done():
                return
            try:
                await asyncio.wait_for(page.evaluate("1"), ping_s)
                last = clock()
            except Exception:  # no answer (or the page is mid-navigation: counted as quiet)
                if clock() - last >= idle_s:
                    why = f"the page didn't answer for {idle_s:.0f} s"
                    task.cancel()
                    return

    watchdog = asyncio.ensure_future(dog())
    try:
        return await task
    except asyncio.CancelledError as e:
        if why:
            raise BrowserTimeoutError(why) from e
        raise
    finally:
        watchdog.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await watchdog


__all__ = [
    "ACTION_S",
    "API_S",
    "CONNECT_S",
    "IDLE_S",
    "PING_S",
    "BrowserOutOfMinutesError",
    "BrowserTimeoutError",
    "BrowserUnavailableError",
    "connect",
    "retried",
    "watched",
    "with_timeouts",
    "within",
]
