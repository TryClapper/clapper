"""Getting the person's attention: a desktop notification and the browser window brought to the front.
Best effort, no new dependency: ``osascript`` on macOS, ``notify-send`` on Linux; anything missing is
skipped quietly (the local web page and the chat say the same)."""

from __future__ import annotations

import shutil
import subprocess
import sys
from typing import Any

from clapper_walkthrough_core import events as ev

LOUD = frozenset({"login_needed", "code_needed", "risky_action", "stuck", "done", "failed"})
"""the events worth a notification"""


def _quote(s: str) -> str:
    return s.replace("\\", "\\\\").replace('"', '\\"')


def desktop(title: str, text: str) -> bool:
    """Show a desktop notification. True when one was sent."""
    try:
        if sys.platform == "darwin" and shutil.which("osascript"):
            script = f'display notification "{_quote(text[:200])}" with title "{_quote(title[:80])}"'
            subprocess.run(["osascript", "-e", script], check=False, timeout=5, capture_output=True)  # noqa: S603,S607
            return True
        if shutil.which("notify-send"):
            subprocess.run(["notify-send", title[:80], text[:200]], check=False, timeout=5)  # noqa: S603,S607
            return True
    except (OSError, subprocess.SubprocessError):
        return False
    return False


def front(pid: int | None) -> bool:
    """Bring the browser window of process ``pid`` to the front (macOS; elsewhere the page does it)."""
    if pid is None or sys.platform != "darwin" or not shutil.which("osascript"):
        return False
    script = (
        f'tell application "System Events" to set frontmost of (first process whose unix id is {pid}) to true'
    )
    try:
        r = subprocess.run(["osascript", "-e", script], check=False, timeout=5, capture_output=True)  # noqa: S603,S607
        return r.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


class Desktop:
    """The event channel's desktop listener."""

    name = "desktop"

    def __init__(self, send: Any = desktop) -> None:
        self.send = send
        self.sent: list[str] = []

    def on_event(self, event: ev.Event) -> Any:
        if event.kind in LOUD:
            title = {
                "login_needed": "Log in to continue",
                "code_needed": "Your sign-in code or link",
                "risky_action": "Press this button?",
                "stuck": "The walkthrough needs you",
                "done": "Your walkthrough video is ready",
                "failed": "The walkthrough stopped",
            }[event.kind]
            if self.send(title, event.text):
                self.sent.append(event.kind)
        return None
