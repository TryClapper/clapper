"""The local app's API: the shapes Clapper's own screens already read (the Agent's chats and their cards, Studio's
video rows, Brand's brands, the Claude key, the settings), made from what is on this computer: each walkthrough's
take folder (its ``chat.json``, ``run.json``, the event channel, ``brand.json``, ``cost.json``, ``video.mp4``)
under the videos folder, from this app or from the Claude Code plugin alike.

A chat is a take folder. Its messages are what the person typed (``chat.json``), then the run's events, each as
the card the Agent shows for it: the login hand-off, the risky-step and stuck questions (answers go back into
the channel: the first one counts), the brand read from the app, progress with what the AI has cost so far,
the finished video, a failure.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Final, Protocol
from urllib.parse import urlsplit

from clapper_walkthrough_core import events as ev

from . import brand as brands
from .keys import MODELS, Keys, Settings

STAGES: Final = [("login", "Logging in"), ("explore", "Finding the steps"), ("take", "Recording the steps"),
                 ("script", "Writing the voice-over"), ("voice", "Recording the voice"),
                 ("film", "Putting the video together")]  # fmt: skip
CHAT: Final = "chat.json"
EVENT_IDS: Final = 1000
"""a run event's message id is this plus ten times its sequence number (:func:`event_id`); what the person
typed before the run counts from 1, and what they typed later sits just after the event before it"""
AGAIN: Final = [{"value": "again", "label": "Try again"}]
STOPPED: Final = "The app was closed or restarted before this walkthrough finished."
LEFT_OVER: Final = ("steps.json", "pending.json", "script.json", "plan.json", "events.json")
"""a stopped walkthrough's own files, cleared when it's tried again (the saved login is kept)"""


def event_id(seq: int) -> int:
    return EVENT_IDS + 10 * seq


URL: Final = re.compile(
    r"(https?://[^\s,;]+|(?<![@\w])(?:localhost|127\.0\.0\.1|[a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z]{2,})(?::\d+)?(?:/[^\s,;]*)?)",
    re.I,
)
FILLER: Final = re.compile(
    r"^(please\s+)?(?:(?:(?:make|create|record)\s+(?:me\s+)?)?(?:a\s+|an\s+)?(?:short\s+)?"
    r"(?:walkthrough|how-?to|tutorial|video|demo)(?:\s+video)?(?:\s+(?:of|on|about|for|showing|that\s+shows))?"
    r"(?:\s+how\s+to)?|show\s+(?:me\s+)?how\s+to)\s*",
    re.I,
)
ASK_APP: Final = "Which app? Give me its address (for example app.acme.com) and the task to show."
ASK_TASK: Final = 'What should the video show in it? Say the task, for example "invite a teammate".'
NO_KEY: Final = "Connect Claude in Connectors to start."


class Ctx(Protocol):
    out: Path
    home: Path

    def agent(self) -> Any: ...


def claude_key(ctx: Ctx) -> str | None:
    """The person's Claude key: the host's own when it keeps one (Clapper Open Source's page keeps it in its
    ``.env``), else this app's (:class:`.keys.Keys`)."""
    own = getattr(ctx, "claude_key", None)
    return own() if callable(own) else Keys(ctx.home).get("anthropic")


def api_of(ctx: Ctx) -> str:
    """Where this host serves this API (Clapper Open Source's page: ``/api/wt``), for the addresses it hands out
    (a chat's logo)."""
    return str(getattr(ctx, "api_base", "") or "/api")


def no_key(ctx: Ctx) -> str:
    """What to say when there's no key: where this host's page takes it."""
    return str(getattr(ctx, "no_key_text", "") or NO_KEY)


def err(status: int, code: str, message: str) -> tuple[int, Any]:
    return status, {"error": {"code": code, "message": message}}


def iso(t: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def _json(path: Path) -> dict[str, Any]:
    try:
        got = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


def _made(folder: Path) -> float:
    for name in (CHAT, "run.json"):
        with_it = folder / name
        if with_it.is_file():
            return with_it.stat().st_mtime if name == "run.json" else float(_json(with_it).get("at") or 0)
    return 0.0


def chats(out: Path) -> list[Path]:
    """Every walkthrough's folder, newest first: made here (``chat.json``) or by the plugin (``run.json``)."""
    found = {p.parent for p in out.glob(f"*/{CHAT}")} | {p.parent for p in out.glob("*/run.json")}
    return sorted(found, key=_made, reverse=True)


def runs(out: Path) -> list[Path]:
    return [f for f in chats(out) if (f / "run.json").is_file()]


def _title(folder: Path, run: dict[str, Any]) -> str:
    try:
        return str(json.loads((folder / "script.json").read_text())["headline"])
    except (OSError, ValueError, KeyError):
        return str(run.get("task") or _json(folder / CHAT).get("title") or folder.name)


def _rows(folder: Path) -> list[dict[str, Any]]:
    path = folder / ev.FILE
    out = []
    for line in path.read_text().splitlines() if path.is_file() else []:
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def _stopped(run: dict[str, Any]) -> bool:
    """A run whose maker went away (its process ended) before it finished."""
    from .web import STALE_S, alive

    if not run or run.get("stage") in ("done", "failed"):
        return False
    return not (time.time() - float(run.get("alive_at") or 0) < STALE_S and alive(int(run.get("pid") or 0)))


def chat_of(folder: Path) -> dict[str, Any]:
    run = _json(folder / "run.json")
    chat = _json(folder / CHAT)
    stage = str(run.get("stage") or "")
    rows = _rows(folder)
    asked = {r.get("id") for r in rows if r.get("id")} - {
        r.get("of") for r in rows if r.get("kind") in ("answer", "closed")
    }
    if not run:
        status = "open"
    elif stage == "done":
        status = "done"
    elif stage == "failed" or _stopped(run):
        status = "failed"
    else:
        status = "waiting" if asked else "working"
    made = _made(folder)
    title = str(chat.get("title") or run.get("task") or folder.name)
    return {"id": folder.name, "title": title[:80], "status": status,
            "projectId": folder.name if (folder / "video.mp4").is_file() else None, "jobId": None,
            "createdAt": iso(made), "updatedAt": iso(made)}  # fmt: skip


def _cost(folder: Path) -> float | None:
    from .app_agent import spent

    got = spent(folder)
    return round(float(got["usd"]), 4) if got and "usd" in got else None


def messages_of(folder: Path, api: str = "/api") -> list[dict[str, Any]]:
    """What the person typed, then the run's events as the Agent's messages (the cards its screen draws)."""
    run = _json(folder / "run.json")
    rows = _rows(folder)
    answers = {r["of"]: r.get("answer") for r in rows if r.get("kind") == "answer"}
    closed = {r["of"]: r.get("why") for r in rows if r.get("kind") == "closed"}
    msgs: list[dict[str, Any]] = []
    lines = _json(folder / CHAT).get("lines") or []
    if not lines and run:  # made by the plugin: its ask in a line
        lines = [{"role": "person", "text": f"Make a walkthrough of {run.get('task', '')} on {run.get('url', '')}",
                  "at": _made(folder)}]  # fmt: skip
    told = [
        (float(r.get("at") or 0), int(r.get("seq") or 0))
        for r in rows
        if r.get("kind") not in ("answer", "closed", "ref")
    ]
    after: dict[int, int] = {}
    for i, line in enumerate(lines[: EVENT_IDS - 1]):
        at = float(line.get("at") or 0)
        before = max((seq for t, seq in told if t <= at), default=0)
        if before:  # typed while (or after) a walkthrough ran: right after the event before it
            after[before] = after.get(before, 0) + 1
            n = event_id(before) + min(after[before], 9)
        else:
            n = i + 1
        msgs.append({"id": n, "role": line.get("role") or "person", "kind": "text",
                     "body": {"text": str(line.get("text") or "")}, "answer": None, "createdAt": iso(at)})  # fmt: skip
    progress: dict[str, Any] | None = None
    cost = _cost(folder)
    for r in rows:
        kind, d = r.get("kind"), r.get("data") or {}
        at = iso(float(r.get("at") or 0))
        answer = answers.get(r.get("id")) if r.get("id") else None
        base = {"id": event_id(int(r.get("seq") or 0)), "role": "agent", "answer": answer,
                "answeredAt": at if answer else None, "createdAt": at}  # fmt: skip
        if kind == "login_needed":
            why = closed.get(r["id"])
            state = "waiting" if r["id"] not in closed else why if why in ("done", "stopped") else "gave_up"
            msgs.append({**base, "kind": "login", "answer": None,
                         "body": {"host": d.get("host", ""), "live_view_url": "", "state": state, "window": True}})  # fmt: skip
        elif kind == "code_needed":
            msgs.append({**base, "kind": "text", "answer": None, "body": {"text": r.get("text", "")}})
        elif kind == "risky_action":
            msgs.append({**base, "kind": "confirm", "body": {"step": 0, "title": d.get("title") or "Press it?",
                         "detail": r.get("text", ""), "options": r.get("options") or []}})  # fmt: skip
        elif kind == "stuck":
            msgs.append({**base, "kind": "stuck", "body": {"title": d.get("title") or "I'm stuck",
                         "detail": r.get("text", ""), "options": r.get("options") or None}})  # fmt: skip
        elif kind == "progress" and d.get("brand"):
            b = brands.load(folder)
            logo = f"{api}/agent/chats/{folder.name}/logo" if b.get("logo") else None
            msgs.append({**base, "kind": "brand", "body": {"state": "ready", "detail": None, "logo_url": logo,
                         "name": b.get("name") or None,
                         "colors": [b["primary"], b["background"], b["text"]], "font": b.get("font") or None,
                         "screenshots": None, "page_url": None}})  # fmt: skip
        elif kind == "progress":
            stage = str(d.get("stage") or "")
            names = [s for s, _ in STAGES]
            i = names.index(stage) if stage in names else 0
            body = {"stages": [{"label": label, "state": "done" if j < i else "active" if j == i else "todo"}
                               for j, (_, label) in enumerate(STAGES)], "pct": None, "text": r.get("text"),
                    "cost_usd": cost}  # fmt: skip
            if progress is None:
                progress = {**base, "kind": "progress", "body": body}
                msgs.append(progress)
            else:
                progress["body"] = body
        elif kind == "done":
            msgs.append({**base, "kind": "video", "body": {"project_id": folder.name, "title": _title(folder, run),
                         "duration_s": d.get("length_s"), "cost_usd": cost,
                         "mode": "walkthrough"}})  # fmt: skip
            if progress is not None:
                for s in progress["body"]["stages"]:
                    s["state"] = "done"
            progress = None
        elif kind == "failed":
            msgs.append({**base, "kind": "error", "body": {"title": "The walkthrough stopped",
                         "detail": r.get("text", ""), "options": AGAIN}})  # fmt: skip
            progress = None  # a walkthrough tried again gets its own progress card
    last_seq = max((seq for _, seq in told), default=0)
    if (
        run
        and _stopped(run)
        and not any(m["kind"] == "error" and m["id"] > event_id(last_seq) - 10 for m in msgs)
    ):
        msgs.append({"id": event_id(last_seq) + 9, "role": "agent", "kind": "error", "answer": None,
                     "createdAt": iso(time.time()), "body": {"title": "The walkthrough stopped", "options": AGAIN,
                     "detail": f"{STOPPED} Try again to start it over (you won't need to log in again)."}})  # fmt: skip
    msgs.sort(key=lambda m: m["id"])
    live = bool(run) and run.get("stage") not in ("done", "failed") and not _stopped(run)
    errors = [m for m in msgs if m["kind"] == "error"]
    for m in errors:  # only the last stop can be tried again; an earlier one was
        if m is not errors[-1] or live:
            m["answer"] = {"value": "again"}
    return msgs


def video_rows(out: Path) -> list[dict[str, Any]]:
    rows = []
    for f in runs(out):
        run = _json(f / "run.json")
        stage = str(run.get("stage") or "")
        if (f / "video.mp4").is_file():
            status = "succeeded"
        elif stage == "failed" or _stopped(run):
            status = "failed"
        else:
            status = "running"
        length = None
        try:
            plan = json.loads((f / "plan.json").read_text())
            from .film import length as film_length

            length = round(film_length(plan) / 60, 3)
        except (OSError, ValueError, KeyError):
            pass
        rows.append({"projectId": f.name, "title": _title(f, run), "url": str(run.get("url") or ""), "status": status,
                     "createdAt": iso(_made(f)), "minutes": length, "costUsd": _cost(f)})  # fmt: skip
    return rows


# ---------------------------------------------------------------- brands
def _override(home: Path, host: str) -> dict[str, Any]:
    return _json(home / "brands" / f"{re.sub(r'[^a-z0-9.-]', '', host)}.json") if host else {}


def brand_rows(ctx: Ctx) -> dict[str, Any]:
    """One brand per app (its host): the newest walkthrough's reading, with the person's own changes over it."""
    seen: dict[str, dict[str, Any]] = {}
    for f in runs(ctx.out):
        run = _json(f / "run.json")
        host = (urlsplit(str(run.get("url") or "")).hostname or "").lower()
        if not host or host in seen or not (f / brands.FILE).is_file():
            continue
        b = brands.load(f)
        mine = _override(ctx.home, host)
        seen[host] = {
            "id": host, "name": mine.get("name") or b.get("name") or host, "website": str(run.get("url") or ""),
            "host": host, "logoUrl": f"{api_of(ctx)}/agent/chats/{f.name}/logo" if b.get("logo") else None,
            "logoDarkUrl": None, "background": mine.get("background") or b["background"],
            "text": mine.get("text") or b["text"], "accent": mine.get("primary") or b["primary"],
            "font": mine.get("font") or b.get("font") or "", "siteFont": b.get("font") or None,
            "changed": sorted(k for k in mine if k in ("name", "background", "text", "font")) + (["accent"] if mine.get("primary") else []),
            "isDefault": not seen, "state": "ready", "source": host,
            "readAt": iso((f / brands.FILE).stat().st_mtime), "updatedAt": None,
        }  # fmt: skip
    return {"brands": list(seen.values()), "fonts": []}


def brand_patch(ctx: Ctx, host: str, body: dict[str, Any]) -> tuple[int, Any]:
    """The person's own changes to an app's brand: kept for this app's next walkthroughs."""
    rows = {b["id"]: b for b in brand_rows(ctx)["brands"]}
    if host not in rows:
        return err(404, "not_found", "No such brand.")
    mine = _override(ctx.home, host)
    for theirs, ours in (("name", "name"), ("background", "background"), ("text", "text"), ("accent", "primary"),
                         ("font", "font")):  # fmt: skip
        if theirs in body:
            value = str(body[theirs] or "").strip()
            if ours in ("background", "text", "primary") and value and not brands.hex_of(value):
                return err(400, "bad_colour", f"{theirs} must be a colour like #2f5bea")
            mine[ours] = (
                brands.hex_of(value) if ours in ("background", "text", "primary") else value[:60]
            ) or None
    mine = {k: v for k, v in mine.items() if v}
    d = ctx.home / "brands"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{re.sub(r'[^a-z0-9.-]', '', host)}.json").write_text(json.dumps(mine, indent=1))
    return 200, {b["id"]: b for b in brand_rows(ctx)["brands"]}[host]


def apply_override(home: Path, folder: Path, url: str) -> None:
    """The person's own changes to this app's brand, over what was read (for a new walkthrough)."""
    mine = _override(home, (urlsplit(url).hostname or "").lower())
    if mine and (folder / brands.FILE).is_file():
        try:
            brands.correct(
                folder,
                {k: mine.get(k) for k in ("primary", "background", "text", "font", "name") if mine.get(k)},
            )
        except ValueError:
            pass


# ---------------------------------------------------------------- keys and settings
def key_state(home: Path) -> dict[str, Any]:
    key = Keys(home).get("anthropic")
    return {"set": bool(key), "last4": key[-4:] if key else None}


def check_anthropic(key: str) -> str | None:
    """None when Anthropic takes the key (one free call: the list of models), else why not."""
    import anthropic

    try:
        anthropic.Anthropic(api_key=key, max_retries=1, timeout=20).models.list(limit=1)
    except anthropic.AuthenticationError:
        return "Anthropic didn't accept that key. Copy it again from console.anthropic.com."
    except anthropic.PermissionDeniedError:
        return "That key can't be used for the API. Make a new one in console.anthropic.com."
    except anthropic.APIConnectionError:
        return "I couldn't reach Anthropic to check the key. Check the internet connection."
    except anthropic.APIStatusError as e:
        return f"Anthropic couldn't check the key just now (error {e.status_code}). Try again."
    return None


def check_elevenlabs(key: str) -> str | None:
    """None when ElevenLabs takes the key (a free call), else why not."""
    import urllib.error
    import urllib.request

    req = urllib.request.Request("https://api.elevenlabs.io/v1/models", headers={"xi-api-key": key})
    try:
        with urllib.request.urlopen(req, timeout=20):  # noqa: S310 - a fixed https address
            return None
    except urllib.error.HTTPError as e:
        body = e.read(2000).decode("utf-8", "replace")
        if e.code == 401 and "invalid_api_key" in body:
            return "ElevenLabs didn't accept that key."
        return (
            None if e.code in (401, 403) else f"ElevenLabs couldn't check the key just now (error {e.code})."
        )
    except OSError:
        return "I couldn't reach ElevenLabs to check the key. Check the internet connection."


class Kokoro:
    """Installing the optional Kokoro voice (about 1 GB), in the background, its progress kept to show."""

    def __init__(self) -> None:
        self.state = "idle"
        self.line = ""
        self.started = 0.0
        self.lock = threading.Lock()

    def view(self) -> dict[str, Any]:
        from . import voice

        installed = voice.kokoro_installed()
        state = "installed" if installed and self.state != "installing" else self.state
        return {
            "state": state,
            "line": self.line,
            "seconds": round(time.time() - self.started) if self.started else 0,
        }

    def start(self, home: Path) -> None:
        with self.lock:
            if self.state == "installing":
                return
            self.state, self.line, self.started = "installing", "Starting…", time.time()
        threading.Thread(target=self._go, args=(home,), daemon=True).start()

    def _go(self, home: Path) -> None:
        uv = shutil.which("uv")
        cmd = (
            [uv, "pip", "install", "--python", sys.executable]
            if uv
            else [sys.executable, "-m", "pip", "install"]
        )
        try:
            p = subprocess.Popen([*cmd, "kokoro>=0.9.4", "soundfile>=0.12"], stdout=subprocess.PIPE,  # noqa: S603
                                 stderr=subprocess.STDOUT, text=True)  # fmt: skip
            assert p.stdout is not None
            for line in p.stdout:
                if line.strip():
                    self.line = line.strip()[:160]
            ok = p.wait() == 0
        except OSError:
            ok = False
        if ok:
            import importlib

            importlib.invalidate_caches()
            Settings(home).set_voice("kokoro")
            self.state, self.line = "installed", "Installed. Walkthroughs are read with Kokoro now."
        else:
            self.state = "failed"


KOKORO = Kokoro()


def settings_view(home: Path) -> dict[str, Any]:
    from . import voice
    from .app_agent import LABELS, PRICES

    s = Settings(home)
    return {
        "voice": s.voice() or "system",
        "kokoro_installed": voice.kokoro_installed(),
        "kokoro": KOKORO.view(),
        "elevenlabs_key": Keys(home).describe("elevenlabs"),
        "model": s.model(),
        "models": [
            {"id": m, "label": LABELS[m], "input": PRICES[m][0], "output": PRICES[m][1]} for m in MODELS
        ],
    }


def settings_post(home: Path, body: dict[str, Any]) -> tuple[int, Any]:
    keys, s = Keys(home), Settings(home)
    try:
        if body.get("elevenlabs_key"):
            key = str(body["elevenlabs_key"]).strip()
            if body.get("test", True) and (why := check_elevenlabs(key)):
                return err(400, "key_refused", why)
            keys.save("elevenlabs", key)
        if body.get("forget_key"):
            keys.forget("elevenlabs")
            if s.voice() == "elevenlabs":
                s.set_voice("system")
        if body.get("voice"):
            voice = str(body["voice"])
            if voice == "elevenlabs" and not keys.get("elevenlabs"):
                return err(400, "no_key", "Connect ElevenLabs first.")
            s.set_voice(voice)
        if body.get("model"):
            s.set_model(str(body["model"]))
    except ValueError as e:
        return err(400, "bad", str(e))
    return 200, settings_view(home)


# ---------------------------------------------------------------- starting a walkthrough from the chat
def parse(text: str) -> tuple[str, str]:
    """The app's address and the task in what the person typed ("" for what isn't there)."""
    m = URL.search(text or "")
    url = ""
    if m:
        url = m.group(0).rstrip(".)")
        if not url.lower().startswith(("http://", "https://")):
            local = url.lower().startswith(("localhost", "127.0.0.1"))
            url = ("http://" if local else "https://") + url
    rest = (text[: m.start()] + " " + text[m.end() :]) if m else (text or "")
    rest = re.sub(r"\s+(on|in|at|for)\s*$", "", re.sub(r"\s+", " ", rest).strip(" .,:;"))
    rest = re.sub(r"\s+(on|in|at)\s+(the\s+)?(app|site)?\s*$", "", rest, flags=re.I)
    task = FILLER.sub("", rest).strip(" .,:;")
    return url, task[:200]


def _save_chat(folder: Path, chat: dict[str, Any]) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / CHAT).write_text(json.dumps(chat, indent=1, ensure_ascii=False))


def _line(chat: dict[str, Any], role: str, text: str) -> None:
    chat.setdefault("lines", []).append({"role": role, "text": text[:4000], "at": round(time.time(), 3)})


def _go_on(ctx: Ctx, folder: Path, chat: dict[str, Any]) -> tuple[int, Any] | None:
    """Start the walkthrough once the chat has the app and the task; else ask for what's missing."""
    url, task = chat.get("url") or "", chat.get("task") or ""
    if not url:
        _line(chat, "agent", ASK_APP)
    elif not task:
        _line(chat, "agent", ASK_TASK)
    else:
        key = claude_key(ctx)
        if not key:
            _save_chat(folder, chat)
            return err(409, "no_key", no_key(ctx))
        agent = ctx.agent()
        if agent.busy() is not None:
            _line(chat, "agent", "I'm making another walkthrough right now. Ask again once it's done.")
        else:
            chat["title"] = task[:1].upper() + task[1:]
            _save_chat(folder, chat)
            agent.start(folder, url, task, key, Settings(ctx.home).model())
            return None
    _save_chat(folder, chat)
    return None


def start_chat(ctx: Ctx, text: str) -> tuple[int, Any]:
    from .run import slug

    text = (text or "").strip()
    if not text:
        return err(400, "empty", "Say what the video should show.")
    url, task = parse(text)
    folder = ctx.out / f"{slug(task or 'walkthrough')}-{time.strftime('%Y%m%d-%H%M%S')}"
    n = 1
    while folder.exists():
        n += 1
        folder = folder.with_name(f"{folder.name}-{n}")
    chat: dict[str, Any] = {
        "title": (task or text)[:80],
        "url": url,
        "task": task,
        "at": round(time.time(), 3),
    }
    _line(chat, "person", text)
    stop = _go_on(ctx, folder, chat)
    if stop is not None:
        return stop
    return 200, {"chat": chat_of(folder), "messages": messages_of(folder, api_of(ctx))}


def again(ctx: Ctx, folder: Path) -> tuple[int, Any]:
    """Make a stopped or failed walkthrough again: the same app and task, on the saved login."""
    run, chat = _json(folder / "run.json"), _json(folder / CHAT)
    url, task = str(run.get("url") or chat.get("url") or ""), str(run.get("task") or chat.get("task") or "")
    if run.get("stage") == "done" or (run and not _stopped(run) and run.get("stage") != "failed"):
        return err(409, "not_stopped", "This walkthrough isn't stopped.")
    if not url or not task:
        return err(409, "nothing", "There's nothing to try again here. Start a new walkthrough.")
    key = claude_key(ctx)
    if not key:
        return err(409, "no_key", no_key(ctx))
    agent = ctx.agent()
    if agent.busy() is not None:
        return err(409, "busy", "I'm making another walkthrough right now. Try again once it's done.")
    channel = ev.Channel(folder)
    for q in channel.pending():  # a run that was cut off left its questions open
        channel.close(q.id, "stopped")
    if _stopped(run) and not any(
        r.get("kind") == "failed" for r in _rows(folder)[-1:]
    ):  # keep the stop in the chat
        channel.emit("failed", STOPPED, reason="stopped")
    for name in LEFT_OVER:
        (folder / name).unlink(missing_ok=True)
    agent.start(folder, url, task, key, Settings(ctx.home).model())
    return 200, {"ok": True}


def say(ctx: Ctx, folder: Path, text: str) -> tuple[int, Any]:
    text = (text or "").strip()
    if not text:
        return err(400, "empty", "Say something first.")
    chat = _json(folder / CHAT)
    run = _json(folder / "run.json")
    if run:
        if run.get("stage") == "done":
            _line(chat, "person", text)
            _line(chat, "agent", "This walkthrough is made. For another one, press New walkthrough.")
            _save_chat(folder, chat)
            return 200, {"ok": True}
        if run.get("stage") == "failed" or _stopped(run):  # any message tries it again
            got = again(ctx, folder)
            if got[0] == 200:
                _line(chat, "person", text)
                _save_chat(folder, chat)
            return got
        url, _ = parse(text)
        did = ctx.agent().say(folder.name, text, url)
        if did is None:
            return err(
                409,
                "busy",
                "I'm on it. Answer on the cards when I ask; start a new walkthrough for another video.",
            )
        _line(chat, "person", text)
        _save_chat(folder, chat)
        return 200, {"ok": True}
    url, task = parse(text)
    _line(chat, "person", text)
    chat["url"] = chat.get("url") or url
    if not chat.get("task") or (task and not url):
        chat["task"] = task or chat.get("task") or ""
    stop = _go_on(ctx, folder, chat)
    return stop or (200, {"ok": True})


def answer(ctx: Ctx, folder: Path, message_id: int, body: dict[str, Any]) -> tuple[int, Any]:
    if (body.get("answer") or {}).get("value") == "again":  # Try again on a stopped walkthrough's card
        return again(ctx, folder)
    row = next(
        (r for r in _rows(folder) if event_id(int(r.get("seq") or 0)) == message_id and r.get("id")), None
    )
    if row is None:
        return err(404, "not_found", "Nothing to answer there.")
    channel = ev.Channel(folder)
    if channel.settled(row["id"]) is not None:
        return err(409, "answered", "That was answered already.")
    got = channel.answer(row["id"], {k: str(v)[:2000] for k, v in (body.get("answer") or {}).items()}, "page")
    return 200, {"counted": got}


# ---------------------------------------------------------------- the routes
def route(method: str, path: str, body: dict[str, Any], ctx: Ctx) -> tuple[int, Any] | None:
    """The API's answer for ``method path``, or None when it isn't one of these routes."""
    parts = [p for p in path.split("/") if p]
    out, home = ctx.out, ctx.home
    if parts[:2] == ["api", "agent"]:
        if parts[2:] == ["kinds"]:
            return 200, []
        if parts[2:] == ["chats"] and method == "GET":
            return 200, [chat_of(f) for f in chats(out)]
        if parts[2:] == ["chats"] and method == "POST":
            return start_chat(ctx, str(body.get("text") or ""))
        if len(parts) >= 4 and parts[2] == "chats":
            folder = next((f for f in chats(out) if f.name == parts[3]), None)
            if folder is None:
                return err(404, "not_found", "No such chat.")
            if len(parts) == 4 and method == "GET":
                return 200, {"chat": chat_of(folder), "messages": messages_of(folder, api_of(ctx))}
            if parts[4:] == ["messages"] and method == "POST":
                return say(ctx, folder, str(body.get("text") or ""))
            if len(parts) == 7 and parts[4] == "messages" and parts[6] == "answer" and method == "POST":
                if not parts[5].isdigit():
                    return err(404, "not_found", "Nothing to answer there.")
                return answer(ctx, folder, int(parts[5]), body)
            if parts[4:] == ["stop"] and method == "POST":
                return 200, {"stopped": ctx.agent().stop(folder.name)}
        return None
    if parts == ["api", "videos"] and method == "GET":
        return 200, video_rows(out)
    if parts[:2] == ["api", "brands"]:
        if len(parts) == 2 and method == "GET":
            return 200, brand_rows(ctx)
        rows = {b["id"]: b for b in brand_rows(ctx)["brands"]}
        if len(parts) == 3 and method == "GET":
            return (200, rows[parts[2]]) if parts[2] in rows else err(404, "not_found", "No such brand.")
        if len(parts) == 3 and method == "PATCH":
            return brand_patch(ctx, parts[2], body)
        if len(parts) == 4 and parts[3] == "read" and method == "POST" and parts[2] in rows:
            return 200, rows[parts[2]]
        return err(400, "not_here", "Brands are read from your app while a walkthrough is made.")
    if parts == ["api", "key"]:
        if method == "GET":
            return 200, key_state(home)
        if method == "PUT":
            key = str(body.get("key") or "").strip()
            if not key:
                return err(400, "empty", "Paste your key first.")
            if why := check_anthropic(key):
                return err(400, "key_refused", why)
            try:
                Keys(home).save("anthropic", key)
            except ValueError as e:
                return err(400, "bad_key", str(e))
            return 200, key_state(home)
        if method == "DELETE":
            Keys(home).forget("anthropic")
            return 200, key_state(home)
    if parts == ["api", "key", "test"] and method == "POST":
        key = Keys(home).get("anthropic")
        if not key:
            return err(400, "no_key", "No key saved yet.")
        if why := check_anthropic(key):
            return err(400, "key_refused", why)
        return 200, {**key_state(home), "ok": True}
    if parts == ["api", "settings"]:
        if method == "GET":
            return 200, settings_view(home)
        if method == "POST":
            return settings_post(home, body)
    if parts == ["api", "kokoro", "install"] and method == "POST":
        KOKORO.start(home)
        return 200, settings_view(home)
    return None
