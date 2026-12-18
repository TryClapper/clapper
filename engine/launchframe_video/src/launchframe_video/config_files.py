"""The files of a video's folder that Claude Code would take its configuration from: a hook, a helper command
or a rule there acts outside the sandbox. No run loads them (both editions start Claude Code with no setting
sources) and the agent can't write them. The same for git's, which Claude Code runs in the folder: no run uses
the real git (``plain_env.NO_GIT_PATH``). Names are compared as a Mac's disk does, ignoring case."""

from __future__ import annotations

import os
import shutil
import unicodedata
from pathlib import Path
from typing import Final

DIRS: Final = (".claude", ".claude-home")
FILES: Final = (".mcp.json", ".claude.json", "settings.json", "settings.local.json")
GIT: Final = (".git", ".gitattributes", ".gitconfig", ".gitmodules")
"""Git's, refused to the file tools anywhere in the folder; the shell may still make them."""


def _fold(text: str) -> str:
    return unicodedata.normalize("NFKC", text).casefold()


def is_config(path: str, root: Path) -> bool:
    """Whether writing ``path`` could change one of them: as it is written, where its folder leads and where
    it leads itself."""
    try:
        p = Path(path.strip()).expanduser()
        p = p if p.is_absolute() else root / p
        seen = (os.path.normpath(p.absolute()), str(p.parent.resolve() / p.name), str(p.resolve()))
        tops = {_fold(str(root.absolute())), _fold(str(root.resolve()))}
    except (OSError, ValueError, RuntimeError):
        return True
    for s in map(_fold, seen):
        top = next((t for t in tops if s.startswith(t + os.sep)), None)
        parts = Path(s[len(top) + 1 :]).parts if top else ()
        if any(x in (*DIRS, *GIT) for x in parts) or (parts and parts[-1] in FILES):
            return True
    return False


def deny_write(root: Path) -> list[Path]:
    """What the sandbox may never write: the ones Claude Code would look for, whether they exist or not."""
    r = root.resolve()
    return [*(r / d for d in DIRS), r / ".mcp.json", r / ".claude.json"]


def empty_home(root: Path) -> Path:
    """Claude Code's own folder in the video's folder, emptied before a run: an earlier run could have left
    anything there (settings, ``.claude.json``, a cached policy), and Claude Code trusts it all. Raises when
    it can't be emptied: the run must not start then."""
    home = root / ".claude-home"
    if home.is_symlink() or home.is_file():
        home.unlink()
    elif home.exists():
        shutil.rmtree(home)
    home.mkdir()
    return home
