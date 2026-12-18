"""Saved logins: the browser's logged-in state for an app (its cookies and local storage), kept on this machine
encrypted, so the next walkthrough of the same app doesn't ask for the login again.

- Encrypted at rest with AES-GCM; the key is a random 32-byte file (``key``, mode 0600) in this tool's folder.
- Deleted 2 hours after it was last used, unless kept on purpose (:meth:`Vault.keep`); every start sweeps.
- ``clapper-walkthrough forget <host>`` deletes it at once (:meth:`Vault.forget`).

Nothing here is ever sent anywhere; nothing typed into the login is read (only the browser's resulting state).
"""

from __future__ import annotations

import json
import os
import re
import secrets
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, Final

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

TTL_S: Final = 2 * 3600
"""a saved login is deleted this long after it was last used"""
_SAFE = re.compile(r"[^a-z0-9.-]")


def host_key(host: str) -> str:
    return _SAFE.sub("_", host.lower().strip())[:200] or "_"


class Vault:
    def __init__(self, home: Path, ttl_s: float = TTL_S, clock: Callable[[], float] = time.time) -> None:
        self.dir = home / "profiles"
        self.home = home
        self.ttl_s = ttl_s
        self.clock = clock
        self.dir.mkdir(parents=True, exist_ok=True)
        os.chmod(self.dir, 0o700)

    def _key(self) -> bytes:
        path = self.home / "key"
        if not path.is_file():
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as f:
                f.write(secrets.token_bytes(32))
        return path.read_bytes()

    def _index(self) -> dict[str, dict[str, Any]]:
        path = self.dir / "index.json"
        try:
            got = json.loads(path.read_text()) if path.is_file() else {}
        except ValueError:
            got = {}
        return got if isinstance(got, dict) else {}

    def _write_index(self, index: dict[str, dict[str, Any]]) -> None:
        path = self.dir / "index.json"
        path.write_text(json.dumps(index, indent=1))
        os.chmod(path, 0o600)

    def save(self, host: str, state: dict[str, Any]) -> None:
        """Keep ``state`` (Playwright's storage state) for ``host``, encrypted."""
        nonce = secrets.token_bytes(12)
        blob = AESGCM(self._key()).encrypt(nonce, json.dumps(state).encode(), host_key(host).encode())
        path = self.dir / f"{host_key(host)}.enc"
        path.write_bytes(nonce + blob)
        os.chmod(path, 0o600)
        index = self._index()
        index[host_key(host)] = {**index.get(host_key(host), {}), "used": self.clock()}
        self._write_index(index)

    def load(self, host: str) -> dict[str, Any] | None:
        """The saved state for ``host`` (and its 2 hours start again), or None."""
        self.sweep()
        path = self.dir / f"{host_key(host)}.enc"
        if not path.is_file():
            return None
        raw = path.read_bytes()
        try:
            plain = AESGCM(self._key()).decrypt(raw[:12], raw[12:], host_key(host).encode())
        except Exception:  # another key or a damaged file: as if none
            self.forget(host)
            return None
        index = self._index()
        index[host_key(host)] = {**index.get(host_key(host), {}), "used": self.clock()}
        self._write_index(index)
        got = json.loads(plain)
        return got if isinstance(got, dict) else None

    def keep(self, host: str, on: bool = True) -> None:
        """Keep ``host``'s login past the 2 hours (until forgotten)."""
        index = self._index()
        index[host_key(host)] = {**index.get(host_key(host), {"used": self.clock()}), "keep": on}
        self._write_index(index)

    def forget(self, host: str) -> bool:
        """Delete ``host``'s saved login now. True if there was one."""
        path = self.dir / f"{host_key(host)}.enc"
        had = path.is_file()
        path.unlink(missing_ok=True)
        index = self._index()
        index.pop(host_key(host), None)
        self._write_index(index)
        return had

    def sweep(self) -> list[str]:
        """Delete every saved login unused for longer than the limit (not the kept ones)."""
        index, gone = self._index(), []
        for key, meta in list(index.items()):
            if not meta.get("keep") and self.clock() - float(meta.get("used") or 0) > self.ttl_s:
                (self.dir / f"{key}.enc").unlink(missing_ok=True)
                index.pop(key)
                gone.append(key)
        for path in self.dir.glob("*.enc"):  # a file the index lost: gone too
            if path.stem not in index:
                path.unlink(missing_ok=True)
                gone.append(path.stem)
        self._write_index(index)
        return gone

    def hosts(self) -> list[str]:
        return sorted(self._index())
