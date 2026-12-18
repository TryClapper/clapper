"""The core's settings: plain values, never read from the environment here.

The host builds a :class:`Config` (each host from its own settings; a host may subclass it for its own
settings) and
installs it with :func:`use`; code inside the core reads :func:`current`. ``use`` takes a :class:`Config` or a
function returning one (read at each use, so a host's settings that change while it runs are seen)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Final

READY_TIMEOUT_S: Final = 30.0


@dataclass(frozen=True)
class Config:
    ready_timeout_s: float = READY_TIMEOUT_S
    """how long a page may take to be ready before the person is asked (:mod:`.ready`)"""


_source: Callable[[], Config] = Config


def use(config: Config | Callable[[], Config]) -> None:
    """Install the host's settings (a value, or a function read at each use)."""
    global _source
    if isinstance(config, Config):
        fixed = config
        _source = lambda: fixed  # noqa: E731
    else:
        _source = config


def current() -> Config:
    return _source()
