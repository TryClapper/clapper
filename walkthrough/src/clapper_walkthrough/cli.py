"""The command line: ``clapper-walkthrough`` (or ``walkthrough``).

  clapper-walkthrough serve           the local app: make walkthroughs in your browser, on your own Anthropic key
  clapper-walkthrough mcp             the tool server Claude Code starts (the plugin's .mcp.json)
  clapper-walkthrough page            the local web page (the tool server starts it, shared by every session)
  clapper-walkthrough doctor          check what's needed (ffmpeg, Chromium, the voice)
  clapper-walkthrough forget <host>   delete the saved login for a site now
  clapper-walkthrough logins          list the saved logins
  clapper-walkthrough demo-app        a local app to try it on (login, a code screen, risky buttons)

Settings, saved logins and videos live in ``~/.clapper-walkthrough`` (``CLAPPER_WALKTHROUGH_HOME`` moves it);
videos in its ``videos/`` (``--out`` for another folder).
"""

from __future__ import annotations

import argparse
import asyncio
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from . import __version__


def home() -> Path:
    d = Path(os.environ.get("CLAPPER_WALKTHROUGH_HOME") or Path.home() / ".clapper-walkthrough")
    d.mkdir(parents=True, exist_ok=True)
    os.chmod(d, 0o700)
    return d


def doctor() -> int:
    ok = True
    for name, good, fix in [
        ("ffmpeg", shutil.which("ffmpeg") is not None, "install ffmpeg (macOS: brew install ffmpeg)"),
        ("Chromium for Playwright", _chromium(), "python -m playwright install chromium"),
    ]:
        print(f"{'ok ' if good else 'MISSING'}  {name}" + ("" if good else f": {fix}"))
        ok = ok and good
    from .voice import kokoro_installed, system

    narrator = system()
    if getattr(narrator, "hint", ""):
        print(f"captions  voice: {narrator.hint}")
    else:
        print(f"ok   voice: the computer's own ({narrator.voice})")
    extra = "" if kokoro_installed() else ": pip install 'clapper-walkthrough[kokoro]', then --voice kokoro"
    print(("ok " if kokoro_installed() else "optional") + "  Kokoro voice (optional)" + extra)
    return 0 if ok else 1


def _chromium() -> bool:
    try:
        r = subprocess.run([sys.executable, "-m", "playwright", "install", "--dry-run", "chromium"],  # noqa: S603
                           capture_output=True, text=True, timeout=30)  # fmt: skip
        out = r.stdout
        for line in out.splitlines():
            if "Install location" in line:
                return Path(line.split(":", 1)[1].strip()).exists()
    except (OSError, subprocess.SubprocessError):
        return False
    return False


def serve_app(out: Path | None, port: int | None, open_it: bool) -> int:
    """``clapper-walkthrough serve``: the local app in the browser until Ctrl-C. Its address stays the same
    from one start to the next (the pass and the port are kept in ``app.json``), so an open tab or a bookmark
    keeps working after a restart."""
    import json
    import secrets
    import webbrowser

    from .web import Web

    folder = (out or home() / "videos").resolve()
    folder.mkdir(parents=True, exist_ok=True)
    info = home() / "app.json"
    try:
        kept = json.loads(info.read_text())
        token = str(kept["token"])
    except (OSError, ValueError, KeyError, TypeError):
        kept, token = {}, secrets.token_urlsafe(18)
    web = Web(folder, port or int(kept.get("port") or 4319), token, home()).start()
    info.write_text(json.dumps({"token": token, "port": web.port}))
    os.chmod(info, 0o600)
    import signal

    def ended(*_: object) -> None:  # a walkthrough still being made is marked stopped, with Try again
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, ended)
    signal.signal(signal.SIGHUP, ended)
    print(f"Clapper Walkthrough is running: {web.url}\nVideos go to {folder}. Ctrl-C to stop.", flush=True)
    if open_it:
        webbrowser.open(web.url)
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        return 0
    finally:
        web.stop()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="clapper-walkthrough", description="Walkthrough videos of a web app.")
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("mcp", help="the tool server Claude Code starts")
    m.add_argument(
        "--out", type=Path, default=None, help="where videos go (default ~/.clapper-walkthrough/videos)"
    )
    m.add_argument(
        "--voice",
        choices=["system", "kokoro", "elevenlabs", "none"],
        default=os.environ.get("CLAPPER_WALKTHROUGH_VOICE") or None,
        help="the voice (default: this machine's choice, else the computer's own)",
    )
    m.add_argument("--port", type=int, default=4319)
    m.add_argument("--notify", action="store_true", default=os.environ.get("CLAPPER_WALKTHROUGH_NOTIFY") == "1",
                   help="also show desktop notifications (everything is told in the chat anyway)")  # fmt: skip
    sv = sub.add_parser("serve", help="the local app, on your own Anthropic key")
    sv.add_argument("--out", type=Path, default=None)
    sv.add_argument("--port", type=int, default=None, help="default: the last one (first time 4319)")
    sv.add_argument("--no-open", action="store_true", help="don't open it in the browser")
    pg = sub.add_parser("page", help="the local web page (the tool server starts it)")
    pg.add_argument("--out", type=Path, default=None)
    pg.add_argument("--port", type=int, default=4319)
    sub.add_parser("doctor", help="check what's needed")
    f = sub.add_parser("forget", help="delete the saved login for a site now")
    f.add_argument("host")
    sub.add_parser("logins", help="list the saved logins")
    d = sub.add_parser("demo-app", help="a local app to try it on")
    d.add_argument("--port", type=int, default=4320)
    a = ap.parse_args(argv)
    if a.cmd == "doctor":
        return doctor()
    if a.cmd == "forget":
        from .vault import Vault

        print("Forgotten." if Vault(home()).forget(a.host) else f"No saved login for {a.host}.")
        return 0
    if a.cmd == "logins":
        from .vault import Vault

        v = Vault(home())
        v.sweep()
        print("\n".join(v.hosts()) or "No saved logins.")
        return 0
    if a.cmd == "demo-app":
        from . import demo_app

        srv, _ = demo_app.serve(a.port)
        print(f"Demo app on http://127.0.0.1:{srv.server_port}  (demo@example.com / demo-password; codes and "
              f"links at /mailbox). Ctrl-C to stop.", flush=True)  # fmt: skip
        try:
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            return 0
    if a.cmd == "serve":
        return serve_app(a.out, a.port, not a.no_open)
    if a.cmd == "page":
        from .web import serve

        out = (a.out or home() / "videos").resolve()
        out.mkdir(parents=True, exist_ok=True)
        serve(home(), out, a.port)
        return 0
    if a.cmd == "mcp":
        from .tools import Session, build

        out = (a.out or home() / "videos").resolve()
        out.mkdir(parents=True, exist_ok=True)
        session = Session(home(), out, voice_name=a.voice, port=a.port, notify=a.notify)
        import signal

        def ended(*_: object) -> None:
            raise SystemExit(0)

        signal.signal(signal.SIGTERM, ended)
        signal.signal(signal.SIGHUP, ended)
        try:
            asyncio.run(build(session).run_stdio_async())
        finally:
            session.stop()  # an unfinished run is shown as stopped on the page, with how to try again
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
