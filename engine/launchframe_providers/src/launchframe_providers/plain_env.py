"""The environment of the programs we start: only names we chose.

The Agent SDK starts Claude Code with everything in this process's environment *under* ``options.env``, and
Claude Code passes its own on to the agent's shell: a name left out of ``options.env`` still gets there
with its value. So every start of the SDK goes through :func:`own`, at the moment of the call, which gives
each name we didn't choose an empty value (tests/video/test_agent_env.py checks every call site)."""

from __future__ import annotations

import dataclasses
import os
from pathlib import Path
from typing import Any, Final, cast

CERTS: Final = ("SSL_CERT_FILE", "SSL_CERT_DIR", "NODE_EXTRA_CA_CERTS")
"""Where the trusted certificates are: file names, and an empty one means no certificates at all."""

KEEP: Final = ("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "USER", "SHELL", "REMOTION_BROWSER", *CERTS)
"""What a program needs to run, none of it ours."""

LOGIN: Final = ("CLAUDE_CONFIG_DIR", "CLAUDE_CODE_OAUTH_TOKEN")
"""Where a developer's own Claude login can be besides ``HOME`` (local development only)."""

_SDK_SETS: Final = ("CLAUDE_CODE_ENTRYPOINT", "CLAUDE_AGENT_SDK_VERSION", "CLAUDECODE", "PWD")
"""The SDK replaces or drops these itself; an empty value of ours would win over its own."""

_SDK_STATE: Final = "CLAUDE_CODE_SDK_READS_SESSION_STATE"
"""The SDK sets this to 1 only when nobody else did, and relies on it."""

NO_GIT: Final = {"GIT_DIR": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null"}
"""Git finds no repository whatever the folder holds (nothing fits under ``/dev/null``) and takes none
of the machine's own configuration: either names programs, which Claude Code's git runs outside the
sandbox."""

NO_GIT_PATH: Final = Path(__file__).parent / "no_git"
"""First in ``PATH``, a ``git`` that only says there is no repository: Claude Code drops :data:`NO_GIT` from
some of the git it runs and looks for a repository itself."""


def plain() -> dict[str, str]:
    """The kept names, for a program we run ourselves."""
    return {k: v for k, v in os.environ.items() if k in KEEP}


def own[T](options: T) -> T:
    """``options`` (``ClaudeAgentOptions``) with every name of this process that they don't set emptied.
    Options without a key are a run on the developer's own login, which keeps :data:`LOGIN`."""
    given: dict[str, str] = cast(Any, options).env
    env = {k: "" for k in list(os.environ) if k not in (*_SDK_SETS, *CERTS)}
    env[_SDK_STATE] = "1"
    if not given.get("ANTHROPIC_API_KEY"):
        env.update({k: os.environ[k] for k in LOGIN if k in os.environ})
        if not env.get("CLAUDE_CONFIG_DIR"):
            env.pop("CLAUDE_CONFIG_DIR", None)  # empty would be a folder's name, not the default folder
    env.update({**given, **NO_GIT})
    if not os.access(NO_GIT_PATH / "git", os.X_OK):
        raise RuntimeError(f"{NO_GIT_PATH / 'git'} must be executable: the run would use the real git")
    env["PATH"] = os.pathsep.join([str(NO_GIT_PATH), env.get("PATH") or os.defpath])
    return cast(T, dataclasses.replace(cast(Any, options), env=env))
