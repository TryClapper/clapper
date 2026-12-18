"""Walkthroughs in the local page: the walkthrough's own API (``clapper_walkthrough.app_api``, the same one
its Claude Code plugin's page uses) under ``/api/wt/``, on the page's Claude key. Its chats, saved logins
and videos stay in the walkthrough's own folder (``~/.clapper-walkthrough``, or ``CLAPPER_WALKTHROUGH_HOME``),
so a walkthrough made from Claude Code shows here too, and one made here is there."""

from __future__ import annotations

import asyncio
import json
import logging
import mimetypes
import os
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any, Final

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, Response

PREFIX: Final = "/api/wt"
NO_KEY: Final = "Add your Claude API key in Settings to start."
MAX_BODY: Final = 20_000

log = logging.getLogger(__name__)


def wt_home() -> Path:
    d = Path(os.environ.get("CLAPPER_WALKTHROUGH_HOME") or Path.home() / ".clapper-walkthrough")
    d.mkdir(parents=True, exist_ok=True)
    return d


class Walkthroughs:
    """The walkthrough API's context (``app_api.Ctx``): its folders, its agent (started on the first
    walkthrough) and the page's key."""

    no_key_text = NO_KEY
    api_base = PREFIX  # the logo addresses it hands out are under /api/wt

    def __init__(self, home: Path, key: Callable[[], str | None]) -> None:
        self.home = home
        self.out = home / "videos"
        self.out.mkdir(parents=True, exist_ok=True)
        self._key = key
        self._agent: Any = None
        self._lock = threading.Lock()

    def claude_key(self) -> str | None:
        return self._key()

    def agent(self) -> Any:
        with self._lock:
            if self._agent is None:
                from clapper_walkthrough.app_agent import Agent

                self._agent = Agent(self.home, self.out)
            return self._agent

    def close(self) -> None:
        with self._lock:
            if self._agent is not None:
                self._agent.close()

    def folder(self, name: str) -> Path | None:
        target = (self.out / name).resolve()
        return target if target.parent == self.out.resolve() and target.is_dir() else None


def mount(app: FastAPI, wt: Walkthroughs) -> None:
    """The walkthrough routes. Only what the page needs: the Agent's chats, the videos, the brands read from
    apps, the voice settings (the key is the page's own, at ``/api/key``)."""

    @app.get(PREFIX + "/videos/{name}/file", include_in_schema=False)
    def video_file(name: str, download: bool = False) -> Response:
        folder = wt.folder(name)
        f = folder / "video.mp4" if folder else None
        if f is None or not f.is_file():
            return JSONResponse(
                {"error": {"code": "not_found", "message": "No such video."}}, status_code=404
            )
        return FileResponse(f, media_type="video/mp4", filename=f"{name}.mp4" if download else None)

    @app.get(PREFIX + "/agent/chats/{name}/logo", include_in_schema=False)
    def chat_logo(name: str) -> Response:
        from clapper_walkthrough import brand as brands

        folder = wt.folder(name)
        logo = brands.load(folder).get("logo") if folder else ""
        f = (folder / logo).resolve() if folder and logo else None
        if f is None or folder is None or folder.resolve() not in f.parents or not f.is_file():
            return Response(status_code=404)
        kind = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
        return Response(
            f.read_bytes(),
            media_type=kind,
            headers={"content-security-policy": "default-src 'none'; style-src 'unsafe-inline'"},
        )

    @app.api_route(PREFIX + "/{path:path}", methods=["GET", "POST", "PATCH", "PUT", "DELETE"],
                   include_in_schema=False)  # fmt: skip
    async def api(path: str, request: Request) -> Response:
        from clapper_walkthrough import app_api

        if path.split("/")[0] == "key":  # the page's own key, never a second one
            return JSONResponse({"error": {"code": "not_found", "message": "Not here."}}, status_code=404)
        body: dict[str, Any] = {}
        if request.method in ("POST", "PUT", "PATCH"):
            raw = await request.body()
            try:
                got = json.loads(raw[:MAX_BODY] or b"{}")
                body = got if isinstance(got, dict) else {}
            except ValueError:
                body = {}
        try:
            answer = await asyncio.to_thread(app_api.route, request.method, "/api/" + path, body, wt)
        except Exception:
            log.warning("the walkthrough API failed on %s %s", request.method, path, exc_info=True)
            return JSONResponse(
                {"error": {"code": "error", "message": "Something went wrong. Try again."}}, status_code=500
            )
        if answer is None:
            return JSONResponse({"error": {"code": "not_found", "message": "Not here."}}, status_code=404)
        status, data = answer
        return JSONResponse(data, status_code=status)
