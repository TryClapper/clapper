"""The LLM port. Every model call in Clapper goes through an :class:`LlmClient` (SPEC §5: every AI
call is logged with input hash, output, model, latency and token cost per video).

The types are plain JSON-shaped models so tests, cassettes and M2 can use them without the SDK;
:mod:`launchframe_providers.anthropic_client` maps them to the Anthropic SDK.
"""

from __future__ import annotations

from typing import Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

Model = str
"""a model id from :data:`launchframe_providers.models.CATALOG` (Claude, or another through OpenRouter)"""
MODELS: tuple[str, ...] = ("claude-opus-5-5", "claude-sonnet-5-5")
"""the Claude models (every model the admin can pick: :mod:`launchframe_providers.models`)"""
Effort = Literal["low", "medium", "high", "xhigh", "max"]
Source = Literal["live", "replay", "fake"]

ContentBlock = dict[str, Any]
"""A response content block as plain JSON (text, tool_use, thinking, ...). Kept verbatim so it can be
passed back unchanged on a retry."""


class LlmTool(BaseModel):
    """A client tool. Sent with ``strict: true`` unless ``strict`` is ``False``, so ``input_schema`` must be
    strict-compatible (see :mod:`launchframe_ai.tool_schema`).

    The API caps strict tools at 24 optional parameters per request. Tool sets over that cap (the fill
    step's per-scene tools) go non-strict and rely on the full client-side validation + retry loop.
    ``None`` means strict and is left out of the cassette key, so existing recordings keep their keys."""

    model_config = ConfigDict(frozen=True)

    name: str
    description: str
    input_schema: dict[str, Any]
    strict: bool | None = None


class LlmMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str | list[dict[str, Any]]


class LlmMeta(BaseModel):
    """Ids put on every cost row. Not part of the cassette key."""

    videoId: str | None = None
    workspaceId: str | None = None
    projectId: str | None = None
    jobId: str | None = None
    """the job that made the call (call log only; the cost ledger keeps its own columns)"""


class CacheMark(BaseModel):
    """A prompt-cache breakpoint: the request's prefix up to the end of this block is cached (Anthropic
    ``cache_control``). ``where``: a system block (``index`` = its position) or a message (``index`` = the
    message's position, ``block`` = its content block, -1 the last). ``ttl``: how long the entry lives after
    its last use (a 1-hour write costs 2x input, a 5-minute one 1.25x; a read 0.1x or less)."""

    model_config = ConfigDict(frozen=True)

    where: Literal["system", "message"]
    index: int
    block: int = -1
    ttl: Literal["5m", "1h"] = "5m"


MOST_CACHE_MARKS: int = 4
"""the API's limit of cache breakpoints in one request"""


class LlmRequest(BaseModel):
    step: str
    """pipeline step, e.g. "storyboard", "fill", "chat" (cassette folder + cost rows)"""
    promptVersion: str
    """prompt version, e.g. "storyboard.v1"; part of the cassette key"""
    model: Model
    effort: Effort
    system: list[str]
    """system blocks in order; a cache breakpoint is placed after the last one"""
    tools: list[LlmTool]
    messages: list[LlmMessage]
    maxTokens: int = Field(gt=0)
    meta: LlmMeta | None = None
    thinking: Literal["adaptive", "disabled"] | None = None
    """``None`` = adaptive (the default everywhere). ``disabled`` for small picks on models that allow it
    (Claude Haiku 5.5 at effort high or below); left out of the cassette key when ``None``."""
    outputSchema: dict[str, Any] | None = None
    """A JSON schema the reply must follow (``output_config.format``): the answer is one text block of
    valid JSON. Left out of the cassette key when ``None``."""
    cache: list[CacheMark] | None = Field(default=None, exclude=True)
    """Where the prompt-cache breakpoints go (``None``: one after the last system block, 5 minutes). At
    most :data:`MOST_CACHE_MARKS` in all; a 1-hour mark never comes after a 5-minute one (the API's rule).
    Never part of the cassette key: it changes what a call costs, not its answer. Clients without prompt
    caching (``claude -p``) ignore it. Never serialized (``model_dump``): a request dumps byte for byte as
    before the field existed; clients read it from the request itself."""


class Usage(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0
    cache_creation_input_tokens: int = 0
    cache_read_input_tokens: int = 0
    cache_creation_1h_input_tokens: int = 0
    """of ``cache_creation_input_tokens``, those written for an hour (priced at 2x input, not 1.25x)"""


class LlmResponse(BaseModel):
    content: list[ContentBlock]
    stopReason: str | None
    model: str
    """model that produced the answer (may differ from the request when a server-side fallback ran)"""
    usage: Usage
    costUsd: float
    latencyMs: int
    source: Source
    inputHash: str
    """sha256 of the normalised request (the cassette key)"""


class LlmClient(Protocol):
    def call(self, req: LlmRequest) -> LlmResponse: ...


def tool_uses(res: LlmResponse) -> list[ContentBlock]:
    return [b for b in res.content if b.get("type") == "tool_use"]


def text_of(res: LlmResponse) -> str:
    return "\n".join(str(b.get("text", "")) for b in res.content if b.get("type") == "text")
