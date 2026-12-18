"""The local web page: where the person sees the runs and answers them.

It is its own small process (``clapper-walkthrough page``), started by the tool server the first time it's
needed and left running, so the page never dies with a Claude Code session or a tool call: it reads
everything from the take folders (each run's ``run.json``, its event channel ``events-person.jsonl``, its
``live.jpg``) and writes answers into the same channel, where the run picks them up (the first answer
counts). A run whose session went away before it finished shows as stopped, with how to try again. It stops
itself after :data:`IDLE_S` with no request.

``http://127.0.0.1:4319/?k=<pass>`` (127.0.0.1 only; a random pass, kept in ``page.json`` in this tool's
folder so every session finds the same page).
"""

from __future__ import annotations

import json
import logging
import mimetypes
import os
import secrets
import subprocess
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Final
from urllib.parse import parse_qs, urlsplit

from clapper_walkthrough_core import events as ev

log = logging.getLogger(__name__)
PAGE = (Path(__file__).parent / "page.html").read_text()
APP: Final = Path(__file__).parent / "app"
"""the local app (Clapper's own screens, built from web/): served when it is there"""
INFO: Final = "page.json"
IDLE_S: Final = 4 * 3600
STALE_S: Final = 20.0
"""a run that hasn't said it's alive for this long, and isn't finished, has stopped"""


def alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except (OSError, ValueError):
        return False


class Web:
    def __init__(
        self, out: Path, port: int = 4319, token: str | None = None, home: Path | None = None
    ) -> None:
        self.out = out
        self.home = home or out.parent
        self.token = token or secrets.token_urlsafe(18)
        try:
            self.server = ThreadingHTTPServer(("127.0.0.1", port), self._handler())
        except OSError:  # the port is taken (another program): any free one
            self.server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self.port = self.server.server_port
        self.last = time.monotonic()
        self._agent: Any = None
        self._agent_lock = threading.Lock()

    def agent(self) -> Any:
        """The local app's agent (:class:`.app_agent.Agent`), started the first time a walkthrough is asked."""
        with self._agent_lock:
            if self._agent is None:
                from .app_agent import Agent

                self._agent = Agent(self.home, self.out)
            return self._agent

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/?k={self.token}"

    def start(self) -> Web:
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def stop(self) -> None:
        if self._agent is not None:
            self._agent.close()
        self.server.shutdown()
        self.server.server_close()

    # ---------------------------------------------------------------- what the page shows
    def runs(self) -> list[Path]:
        found = [p.parent for p in self.out.glob("*/run.json")]
        return sorted(found, key=lambda p: (p / "run.json").stat().st_mtime, reverse=True)

    def folder(self, name: str | None) -> Path | None:
        runs = self.runs()
        if name:
            return next((r for r in runs if r.name == name), None)
        return runs[0] if runs else None

    def state(self, name: str | None = None) -> dict[str, Any]:
        folder = self.folder(name)
        earlier = [
            {"name": r.name, "path": f"/file/{r.name}/video.mp4"}
            for r in self.runs()
            if (r / "video.mp4").is_file()
        ]
        if folder is None:
            return {"run": None, "earlier": earlier[:20]}
        try:
            run = json.loads((folder / "run.json").read_text())
        except ValueError:
            run = {}
        events, answered = [], {}
        path = folder / ev.FILE
        for line in path.read_text().splitlines() if path.is_file() else []:
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if row.get("kind") in ("answer", "closed"):
                answered[row.get("of")] = row.get("answer") or {"closed": row.get("why")}
            elif row.get("kind") != "ref":
                events.append({k: row.get(k) for k in ("seq", "kind", "text", "id", "options", "data", "at")})
        for e in events:
            if e.get("id"):
                e["settled"] = answered.get(e["id"])
        stage = run.get("stage", "")
        finished = stage in ("done", "failed") or any(e["kind"] in ("done", "failed") for e in events)
        fresh = time.time() - float(run.get("alive_at") or 0) < STALE_S and alive(int(run.get("pid") or 0))
        task, url = run.get("task", ""), run.get("url", "")
        return {
            "run": {
                "name": folder.name, "task": task, "url": url, "stage": stage,
                "video": (folder / "video.mp4").is_file(), "stopped": not finished and not fresh,
                "again": f'Make the walkthrough video of "{task}" on {url} again.',
            },
            "events": events,
            "earlier": earlier[:20],
        }  # fmt: skip

    def _handler(self) -> type[BaseHTTPRequestHandler]:
        web = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: object) -> None:
                return None

            def _ok(self) -> bool:
                web.last = time.monotonic()
                q = parse_qs(urlsplit(self.path).query)
                if q.get("k", [""])[0] and secrets.compare_digest(q["k"][0], web.token):
                    return True
                for part in (self.headers.get("cookie") or "").split(";"):
                    k, _, v = part.strip().partition("=")
                    if k == "wt" and secrets.compare_digest(v, web.token):
                        return True
                return False

            def _send(
                self, body: bytes, kind: str, status: int = 200, extra: dict[str, str] | None = None
            ) -> None:
                self.send_response(status)
                self.send_header("content-type", kind)
                self.send_header("content-length", str(len(body)))
                self.send_header("cache-control", "no-store")
                self.send_header("x-frame-options", "DENY")
                for k, v in (extra or {}).items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(body)

            def _api(self, method: str) -> bool:
                """The app's API (:mod:`.app_api`), for the routes it has."""
                from . import app_api

                path = urlsplit(self.path).path
                if not path.startswith("/api/"):
                    return False
                if not self._ok():
                    self._send(b"no", "text/plain", 403)
                    return True
                parts = [p for p in path.split("/") if p]
                if (
                    method == "GET"
                    and len(parts) == 4
                    and parts[:2] == ["api", "videos"]
                    and parts[3] == "file"
                ):
                    target = (web.out / parts[2] / "video.mp4").resolve()
                    if web.out.resolve() in target.parents and target.is_file():
                        self._file(target, "download" in (urlsplit(self.path).query or ""))
                    else:
                        self._send(b"not found", "text/plain", 404)
                    return True
                if (
                    method == "GET"
                    and len(parts) == 5
                    and parts[:3] == ["api", "agent", "chats"]
                    and parts[4] == "logo"
                ):
                    folder = web.folder(parts[3])
                    from . import brand as brands

                    logo = brands.load(folder).get("logo") if folder else ""
                    if folder and logo:
                        data = (folder / logo).read_bytes()
                        kind = mimetypes.guess_type(logo)[0] or "application/octet-stream"
                        self._send(
                            data,
                            kind,
                            extra={
                                "content-security-policy": "default-src 'none'; style-src 'unsafe-inline'"
                            },
                        )
                    else:
                        self._send(b"", "image/png", 404)
                    return True
                body: dict[str, Any] = {}
                if method in ("POST", "PUT", "PATCH"):
                    n = int(self.headers.get("content-length") or 0)
                    try:
                        got = json.loads(self.rfile.read(min(n, 20000)) or b"{}")
                        body = got if isinstance(got, dict) else {}
                    except ValueError:
                        body = {}
                try:
                    answer = app_api.route(method, path, body, web)
                except Exception:
                    log.warning("the app's API failed on %s %s", method, path, exc_info=True)
                    answer = app_api.err(500, "error", "Something went wrong. Try again.")
                if answer is None:
                    self._send(
                        b'{"error":{"code":"not_found","message":"Not here."}}', "application/json", 404
                    )
                else:
                    self._send(json.dumps(answer[1]).encode(), "application/json", answer[0])
                return True

            def _app(self) -> bool:
                """The built app's files; any other address is the app's own page (it routes itself)."""
                if not APP.is_dir():
                    return False
                path = urlsplit(self.path).path
                target = (APP / path.lstrip("/")).resolve()
                if path not in ("/", "") and APP.resolve() in target.parents and target.is_file():
                    kind = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
                    self._send(target.read_bytes(), kind, extra={"cache-control": "max-age=3600"})
                    return True
                if not self._ok():
                    self._send(b"Open the link the walkthrough printed.", "text/plain", 403)
                    return True
                cookie = {"set-cookie": f"wt={web.token}; Path=/; HttpOnly; SameSite=Strict"}
                self._send((APP / "index.html").read_bytes(), "text/html; charset=utf-8", extra=cookie)
                return True

            def do_DELETE(self) -> None:  # noqa: N802
                if not self._api("DELETE"):
                    self._send(b"no", "text/plain", 404)

            def do_PATCH(self) -> None:  # noqa: N802
                if not self._api("PATCH"):
                    self._send(b"no", "text/plain", 404)

            def do_PUT(self) -> None:  # noqa: N802
                if not self._api("PUT"):
                    self._send(b"no", "text/plain", 404)

            def do_GET(self) -> None:  # noqa: N802
                if self._api("GET"):
                    return
                path = urlsplit(self.path).path
                if (
                    path not in ("/health", "/state", "/live.jpg")
                    and not path.startswith(("/file/", "/api/"))
                    and self._app()
                ):
                    return
                if path == "/health":  # no pass: says only that a page is here, and whose folder
                    body = json.dumps({"page": "clapper-walkthrough", "out": str(web.out)}).encode()
                    return self._send(body, "application/json")
                if not self._ok():
                    return self._send(b"Open the link the walkthrough printed.", "text/plain", 403)
                q = parse_qs(urlsplit(self.path).query)
                name = q.get("run", [""])[0] or None
                cookie = {"set-cookie": f"wt={web.token}; Path=/; HttpOnly; SameSite=Strict"}
                if path in ("/", "/studio"):
                    return self._send(PAGE.encode(), "text/html; charset=utf-8", extra=cookie)
                if path == "/state":
                    return self._send(json.dumps(web.state(name)).encode(), "application/json")
                if path == "/live.jpg":
                    folder = web.folder(name)
                    shot = folder / "live.jpg" if folder else None
                    data = shot.read_bytes() if shot and shot.is_file() else b""
                    return self._send(data, "image/jpeg", 200 if data else 204)
                if path.startswith("/file/"):
                    parts = path.split("/")
                    if len(parts) != 4 or parts[3] != "video.mp4":
                        return self._send(b"not found", "text/plain", 404)
                    target = (web.out / parts[2] / "video.mp4").resolve()
                    if web.out.resolve() not in target.parents or not target.is_file():
                        return self._send(b"not found", "text/plain", 404)
                    return self._file(target, "download" in (urlsplit(self.path).query or ""))
                return self._send(b"not found", "text/plain", 404)

            def _file(self, target: Path, download: bool) -> None:
                data = target.read_bytes()
                kind = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
                extra = {"accept-ranges": "bytes"}
                if download:
                    extra["content-disposition"] = f'attachment; filename="{target.parent.name}.mp4"'
                rng = self.headers.get("range")
                if rng and rng.startswith("bytes="):
                    a, _, b = rng[6:].partition("-")
                    start, end = int(a or 0), int(b) if b else len(data) - 1
                    extra["content-range"] = f"bytes {start}-{end}/{len(data)}"
                    return self._send(data[start : end + 1], kind, 206, extra)
                return self._send(data, kind, 200, extra)

            def do_POST(self) -> None:  # noqa: N802
                if self._api("POST"):
                    return
                if not self._ok() or urlsplit(self.path).path != "/answer":
                    return self._send(b"no", "text/plain", 403)
                n = int(self.headers.get("content-length") or 0)
                try:
                    body = json.loads(self.rfile.read(min(n, 20000)) or b"{}")
                except ValueError:
                    return self._send(b"bad", "text/plain", 400)
                if not isinstance(body, dict) or not body.get("id"):
                    return self._send(b"nothing to answer", "text/plain", 400)
                folder = web.folder(str(body.get("run") or "") or None)
                if folder is None:
                    return self._send(b"nothing to answer", "text/plain", 400)
                answer = {k: str(body[k])[:2000] for k in ("value", "text", "link") if body.get(k)}
                got = ev.Channel(folder).answer(str(body["id"]), answer, "page")
                return self._send(json.dumps({"counted": got}).encode(), "application/json")

        return H


def serve(home: Path, out: Path, port: int = 4319) -> None:
    """Run the page until it has been idle for :data:`IDLE_S` (``clapper-walkthrough page``)."""
    info = home / INFO
    token = None
    try:
        old = json.loads(info.read_text())
        token = old.get("token") if old.get("out") == str(out) else None
    except (OSError, ValueError):
        pass
    web = Web(out, port, token, home).start()
    info.write_text(json.dumps({"port": web.port, "token": web.token, "pid": os.getpid(), "out": str(out)}))
    os.chmod(info, 0o600)
    try:
        while time.monotonic() - web.last < IDLE_S:
            time.sleep(5)
    finally:
        web.stop()


def _answers(port: int, out: Path) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=2) as r:  # noqa: S310 - 127.0.0.1
            got = json.loads(r.read())
        return bool(got.get("page") == "clapper-walkthrough" and got.get("out") == str(out))
    except Exception:
        return False


def ensure(home: Path, out: Path, port: int = 4319, wait_s: float = 15.0) -> str:
    """The page's link, starting the page in its own process (detached from this one) when it isn't running.
    Every Claude Code session on this machine shares it."""
    home.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    info = home / INFO
    try:
        got = json.loads(info.read_text())
        if got.get("out") == str(out) and alive(int(got["pid"])) and _answers(int(got["port"]), out):
            return f"http://127.0.0.1:{got['port']}/?k={got['token']}"
    except (OSError, ValueError, KeyError):
        pass
    before = info.stat().st_mtime if info.is_file() else 0.0
    with (home / "page.log").open("ab") as log:
        subprocess.Popen(  # noqa: S603
            [sys.executable, "-m", "clapper_walkthrough.cli", "page", "--out", str(out), "--port", str(port)],
            stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True,
            env={**os.environ, "CLAPPER_WALKTHROUGH_HOME": str(home)},
        )  # fmt: skip
    end = time.monotonic() + wait_s
    while time.monotonic() < end:
        try:
            if info.stat().st_mtime > before:
                got = json.loads(info.read_text())
                if _answers(int(got["port"]), out):
                    return f"http://127.0.0.1:{got['port']}/?k={got['token']}"
        except (OSError, ValueError, KeyError):
            pass
        time.sleep(0.2)
    raise RuntimeError("the local page didn't start (see page.log in ~/.clapper-walkthrough)")
