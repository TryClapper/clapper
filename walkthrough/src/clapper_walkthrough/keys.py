"""The person's own keys (ElevenLabs; the Anthropic API key for the local app) and this machine's settings
(which voice, which model).

A key is looked for in the environment first (``ELEVENLABS_API_KEY``: a shell profile or Claude Code's
settings ``env``), then where it was saved here: the macOS keychain (``security``, the key passed on stdin,
never on a command line), elsewhere an owner-only file encrypted like the saved logins. A key is only ever
sent to its own provider, never logged, never written into a take folder or an event, shown masked, and
removable (:meth:`Keys.forget`).
"""

from __future__ import annotations

import json
import os
import secrets
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any, Final

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

ENV: Final = {"elevenlabs": "ELEVENLABS_API_KEY", "anthropic": "ANTHROPIC_API_KEY"}
SERVICE: Final = "clapper-walkthrough"
VOICES: Final = ("system", "kokoro", "elevenlabs", "none")
MODELS: Final = ("claude-sonnet-5-5", "claude-opus-5-5", "claude-haiku-5-5")
"""the models the local app's agent may run on (the person's own Anthropic key); the first is the default"""


def masked(key: str) -> str:
    return "••••" + key[-4:] if len(key) > 8 else "••••"


class Keys:
    def __init__(
        self,
        home: Path,
        platform: str | None = None,
        run: Callable[..., Any] = subprocess.run,
        environ: dict[str, str] | None = None,
    ) -> None:
        self.home = home
        self.platform = platform or sys.platform
        self.run = run
        self.environ = os.environ if environ is None else environ

    def _keychain(self) -> bool:
        return self.platform == "darwin" and shutil.which("security") is not None

    def _file(self, name: str) -> Path:
        d = self.home / "secrets"
        d.mkdir(parents=True, exist_ok=True)
        os.chmod(d, 0o700)
        return d / f"{name}.enc"

    def _aes(self) -> AESGCM:
        path = self.home / "key"
        if not path.is_file():
            self.home.mkdir(parents=True, exist_ok=True)
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as f:
                f.write(secrets.token_bytes(32))
        return AESGCM(path.read_bytes())

    def get(self, name: str) -> str | None:
        env = self.environ.get(ENV[name], "").strip()
        if env:
            return env
        return self._stored(name)

    def _stored(self, name: str) -> str | None:
        if self._keychain():
            r = self.run(["security", "find-generic-password", "-s", SERVICE, "-a", name, "-w"],
                         capture_output=True, text=True, check=False)  # fmt: skip
            return (r.stdout.strip() or None) if r.returncode == 0 else None
        path = self._file(name)
        if not path.is_file():
            return None
        raw = path.read_bytes()
        try:
            return self._aes().decrypt(raw[:12], raw[12:], name.encode()).decode()
        except Exception:
            return None

    def where(self, name: str) -> str | None:
        if self.environ.get(ENV[name], "").strip():
            return "environment"
        if self._stored(name) is None:
            return None
        return "macOS keychain" if self._keychain() else "encrypted file"

    def save(self, name: str, key: str) -> str:
        key = key.strip()
        if not key or "\n" in key or len(key) > 400:
            raise ValueError("that doesn't look like a key")
        if self._keychain():
            r = self.run(["security", "add-generic-password", "-s", SERVICE, "-a", name, "-U", "-w"],
                         input=f"{key}\n{key}\n", capture_output=True, text=True, check=False)  # fmt: skip
            if r.returncode == 0:
                return "macOS keychain"
        nonce = secrets.token_bytes(12)
        path = self._file(name)
        path.write_bytes(nonce + self._aes().encrypt(nonce, key.encode(), name.encode()))
        os.chmod(path, 0o600)
        return "encrypted file"

    def forget(self, name: str) -> bool:
        had = self._stored(name) is not None
        if self._keychain():
            self.run(["security", "delete-generic-password", "-s", SERVICE, "-a", name],
                     capture_output=True, check=False)  # fmt: skip
        self._file(name).unlink(missing_ok=True)
        return had

    def describe(self, name: str) -> dict[str, Any]:
        key = self.get(name)
        return {"saved": bool(key), "masked": masked(key) if key else "", "where": self.where(name)}


class Settings:
    """This machine's choices (``settings.json``, owner-only): the voice and the local app's model."""

    def __init__(self, home: Path) -> None:
        self.path = home / "settings.json"

    def read(self) -> dict[str, Any]:
        try:
            got = json.loads(self.path.read_text()) if self.path.is_file() else {}
        except ValueError:
            got = {}
        return got if isinstance(got, dict) else {}

    def voice(self) -> str | None:
        v = self.read().get("voice")
        return v if v in VOICES else None

    def set_voice(self, voice: str) -> None:
        if voice not in VOICES:
            raise ValueError(f"no voice {voice!r}: {', '.join(VOICES)}")
        self._set("voice", voice)

    def model(self) -> str:
        m = self.read().get("model")
        return m if m in MODELS else MODELS[0]

    def set_model(self, model: str) -> None:
        if model not in MODELS:
            raise ValueError(f"no model {model!r}: {', '.join(MODELS)}")
        self._set("model", model)

    def _set(self, name: str, value: str) -> None:
        d = self.read()
        d[name] = value
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(d, indent=1))
        os.chmod(self.path, 0o600)
