"""The models Clapper can use, and which one each AI action uses (the internal admin picks; ``app_settings``).

Claude models go to Anthropic. Any other model goes through OpenRouter's Anthropic-compatible endpoint
(``https://openrouter.ai/api``, the key ``OPENROUTER_API_KEY`` as a bearer token): its ids carry their
maker, ``moonshotai/kimi-k3``. OpenRouter documents Claude Code as working with Anthropic's models only, so
a non-Claude model for the video or a fix is a trial: it may not follow the tools as well.

Nothing changes until the admin picks: :data:`DEFAULTS` are the models every action used before.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Final, Literal

Provider = Literal["anthropic", "openrouter"]
Action = Literal["story", "video", "fix", "check", "helper", "intent", "writeup"]

OPENROUTER_BASE: Final = "https://openrouter.ai/api"
OPENROUTER_KEY_ENV: Final = "OPENROUTER_API_KEY"
MODELS_SETTING: Final = "models"
"""the ``app_settings`` key: ``{"story": "claude-opus-5-5", ...}`` as JSON"""


@dataclass(frozen=True)
class ModelInfo:
    id: str
    name: str
    provider: Provider
    note: str = ""


CATALOG: Final[tuple[ModelInfo, ...]] = (
    ModelInfo(
        "claude-opus-5-5", "Claude Opus 5.5", "anthropic", "the most capable; the default for the big jobs"
    ),
    ModelInfo(
        "claude-sonnet-5-5", "Claude Sonnet 5.5", "anthropic", "faster and about half the price of Opus"
    ),
    ModelInfo(
        "claude-haiku-5-5", "Claude Haiku 5.5", "anthropic", "the smallest and cheapest; for quick reads"
    ),
    ModelInfo("moonshotai/kimi-k3", "Kimi K3", "openrouter", "Moonshot's newest; through OpenRouter"),
    ModelInfo("moonshotai/kimi-k3.1-pro", "Kimi K3.1 Pro", "openrouter", "through OpenRouter"),
    ModelInfo(
        "moonshotai/kimi-k2.7-code", "Kimi K2.7 Code", "openrouter", "tuned for code; through OpenRouter"
    ),
    ModelInfo("moonshotai/kimi-k2.6", "Kimi K2.6", "openrouter", "the cheapest here; through OpenRouter"),
)
BY_ID: Final = {m.id: m for m in CATALOG}

ACTIONS: Final[dict[Action, str]] = {
    "story": "Writing the story",
    "video": "Making the video",
    "fix": "AI fixes (a change asked in plain words)",
    "check": "Checking a story the person changed",
    "helper": "Small helpers (picking the words to highlight in a scene's images and cards)",
    "intent": "Reading what the person asks for in the Agent chat (charged with the job it starts)",
    "writeup": "Writing up a finished video (a help page, how-to, changelog...)",
}
DEFAULTS: Final[dict[Action, str]] = {
    "story": "claude-sonnet-5-5",  # 2026-12-06: launch videos on Sonnet (cost); Opus stays a choice
    "video": "claude-sonnet-5-5",
    "fix": "claude-sonnet-5-5",
    "check": "claude-sonnet-5-5",
    "helper": "claude-sonnet-5-5",
    "intent": "claude-haiku-5-5",
    "writeup": "claude-sonnet-5-5",
}


def via_openrouter(model: str) -> bool:
    """Whether a model's calls go through OpenRouter (every model that isn't Claude)."""
    info = BY_ID.get(model)
    return info.provider == "openrouter" if info is not None else "/" in model


def known(model: str) -> bool:
    return model in BY_ID


def as_choice(raw: Any) -> dict[Action, str]:
    """The model for every action from a stored setting: the defaults, with each known pick on top (an
    unknown action or model is ignored, so a bad row can never stop a video)."""
    out = dict(DEFAULTS)
    if isinstance(raw, dict):
        for action, model in raw.items():
            if action in out and isinstance(model, str) and known(model):
                out[action] = model
    return out
