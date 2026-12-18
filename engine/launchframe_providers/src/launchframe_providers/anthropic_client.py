"""Live Claude client (Messages API via the ``anthropic`` Python SDK).

Request shape follows the claude-api skill for ``claude-opus-5-5`` / ``claude-sonnet-5-5``:

- adaptive thinking (it cannot be disabled on Opus 5.5) and an explicit ``output_config.effort``
  (Opus 5.5 defaults to medium, so it is always set)
- client tools with ``strict: true``; ``tool_choice: auto`` because forced tool choice is rejected on
  these models (the caller names the tool in the prompt and retries once if no call comes back)
- one cache breakpoint after the last system block, so tools + system are cached as one prefix, or the
  breakpoints the request names (``LlmRequest.cache``: a system block, up to four in all, 5 minutes or 1 hour)
- streaming + ``get_final_message()``, because storyboard answers can be long
- server-side refusal fallback (``fallbacks: "default"``, beta ``server-side-fallback-2026-07-01``);
  the answer is priced at the dearest model involved

A model that isn't Claude (``moonshotai/kimi-k3``, :mod:`launchframe_providers.models`) goes to OpenRouter's
Anthropic-compatible endpoint instead, with only the plain Messages API: no thinking or effort settings, no
strict tools, no fallbacks. Its cost is OpenRouter's own figure (``usage.cost``).
"""

from __future__ import annotations

import os
import time
from typing import Any

import anthropic

from launchframe_providers.cost import cost_of, with_openrouter_fee
from launchframe_providers.hashing import request_hash
from launchframe_providers.llm import MOST_CACHE_MARKS, LlmRequest, LlmResponse, Usage
from launchframe_providers.models import OPENROUTER_BASE, OPENROUTER_KEY_ENV, via_openrouter

FALLBACK_BETA = "server-side-fallback-2026-07-01"


class AnthropicLlm:
    def __init__(
        self, *, api_key: str | None = None, fallbacks: bool = True, client: anthropic.Anthropic | None = None
    ) -> None:
        self._api_key = api_key
        self._client = client
        self._openrouter: anthropic.Anthropic | None = None
        self.fallbacks = fallbacks

    @property
    def client(self) -> anthropic.Anthropic:
        # built on first use, so constructing AnthropicLlm needs no credentials
        if self._client is None:
            key = self._api_key
            self._client = anthropic.Anthropic(api_key=key) if key else anthropic.Anthropic()
        return self._client

    @property
    def openrouter(self) -> anthropic.Anthropic:
        """OpenRouter's Anthropic-compatible endpoint, for the models that aren't Claude."""
        if self._openrouter is None:
            key = os.environ.get(OPENROUTER_KEY_ENV)
            if not key:
                raise RuntimeError(
                    f"{OPENROUTER_KEY_ENV} isn't set: models other than Claude go through OpenRouter"
                )
            self._openrouter = anthropic.Anthropic(base_url=OPENROUTER_BASE, auth_token=key, api_key=None)
        return self._openrouter

    def params(self, req: LlmRequest) -> dict[str, Any]:
        """The exact SDK keyword arguments for a request (exposed for tests: no network)."""
        marks = cache_marks(req)
        system: list[dict[str, Any]] = [
            {
                "type": "text",
                "text": t,
                **({"cache_control": marks[("system", i, -1)]} if ("system", i, -1) in marks else {}),
            }
            for i, t in enumerate(req.system)
        ]
        output_config: dict[str, Any] = {"effort": req.effort}
        if req.outputSchema is not None:
            output_config["format"] = {"type": "json_schema", "schema": req.outputSchema}
        p: dict[str, Any] = {
            "model": req.model,
            "max_tokens": req.maxTokens,
            "thinking": {"type": req.thinking or "adaptive"},
            "output_config": output_config,
            "system": system,
            "tools": [
                {
                    "name": t.name,
                    "description": t.description,
                    "input_schema": t.input_schema,
                    "strict": t.strict is not False,
                }
                for t in req.tools
            ],
            "tool_choice": {"type": "auto"},
            "messages": _marked_messages(req, marks),
        }
        if via_openrouter(req.model):  # the plain Messages API: the rest is Claude's own
            for k in ("thinking", "output_config"):
                p.pop(k)
            for t in p["tools"]:
                t.pop("strict")
            return p
        if not req.tools:  # a plain answer (e.g. JSON output): no tools to choose from
            p.pop("tools")
            p.pop("tool_choice")
        if self.fallbacks and not req.model.startswith("claude-haiku"):  # Haiku has no server-side fallback
            p["betas"] = [FALLBACK_BETA]
            p["fallbacks"] = "default"
        return p

    def call(self, req: LlmRequest) -> LlmResponse:
        t0 = time.monotonic()
        msg: Any
        if via_openrouter(req.model):
            with self.openrouter.messages.stream(**self.params(req)) as stream:
                msg = stream.get_final_message()
        else:
            with self.client.beta.messages.stream(**self.params(req)) as stream:
                msg = stream.get_final_message()
        u = msg.usage
        made = getattr(u, "cache_creation", None)
        usage = Usage(
            input_tokens=u.input_tokens or 0,
            output_tokens=u.output_tokens or 0,
            cache_creation_input_tokens=u.cache_creation_input_tokens or 0,
            cache_read_input_tokens=u.cache_read_input_tokens or 0,
            cache_creation_1h_input_tokens=int(getattr(made, "ephemeral_1h_input_tokens", 0) or 0),
        )
        return LlmResponse(
            content=[b.model_dump(mode="json", exclude_none=True) for b in msg.content],
            stopReason=msg.stop_reason,
            model=msg.model,
            usage=usage,
            costUsd=_openrouter_cost(u)
            if via_openrouter(req.model)
            else cost_of(usage, req.model, msg.model),
            latencyMs=round((time.monotonic() - t0) * 1000),
            source="live",
            inputHash=request_hash(req),
        )


def cache_marks(req: LlmRequest) -> dict[tuple[str, int, int], dict[str, str]]:
    """The request's prompt-cache breakpoints as ``{(where, index, block): cache_control}``: ``req.cache``
    when it gives them, else one after the last system block (5 minutes). A message mark's block is resolved
    to its real position (-1: the last). Raises ValueError for more than four marks, a mark on nothing, or a
    1-hour mark after a 5-minute one (the API refuses both)."""
    if req.cache is None:
        return {("system", len(req.system) - 1, -1): {"type": "ephemeral"}} if req.system else {}
    if len(req.cache) > MOST_CACHE_MARKS:
        raise ValueError(f"{len(req.cache)} cache marks: the API takes at most {MOST_CACHE_MARKS}")
    out: dict[tuple[str, int, int], dict[str, str]] = {}
    order: list[tuple[int, int, int, str]] = []  # (system first, index, block, ttl): where each mark sits
    for m in req.cache:
        if m.where == "system":
            if not 0 <= m.index < len(req.system):
                raise ValueError(f"cache mark on system block {m.index}: there are {len(req.system)}")
            key, pos = ("system", m.index, -1), (0, m.index, 0)
        else:
            if not 0 <= m.index < len(req.messages):
                raise ValueError(f"cache mark on message {m.index}: there are {len(req.messages)}")
            content = req.messages[m.index].content
            n = 1 if isinstance(content, str) else len(content)
            b = m.block if m.block >= 0 else n + m.block
            if not 0 <= b < n:
                raise ValueError(f"cache mark on block {m.block} of message {m.index}: it has {n}")
            key, pos = ("message", m.index, b), (1, m.index, b)
        out[key] = {"type": "ephemeral", **({"ttl": "1h"} if m.ttl == "1h" else {})}
        order.append((*pos, m.ttl))
    ttls = [t for *_, t in sorted(order)]
    if "5m" in ttls and "1h" in ttls[ttls.index("5m") :]:
        raise ValueError("a 1-hour cache mark comes after a 5-minute one: longer lives go first")
    return out


def _marked_messages(
    req: LlmRequest, marks: dict[tuple[str, int, int], dict[str, str]]
) -> list[dict[str, Any]]:
    """The messages as the API takes them, each marked block carrying its ``cache_control``."""
    out = []
    for i, m in enumerate(req.messages):
        d = m.model_dump(mode="json")
        here = {b: c for (w, k, b), c in marks.items() if w == "message" and k == i}
        if here:
            blocks = (
                [{"type": "text", "text": d["content"]}] if isinstance(d["content"], str) else d["content"]
            )
            d["content"] = [
                {**blk, "cache_control": here[j]} if j in here else blk for j, blk in enumerate(blocks)
            ]
        out.append(d)
    return out


def _openrouter_cost(usage: Any) -> float:
    """What OpenRouter says the call cost (``usage.cost``, in USD); priced at the dearest tier when it
    doesn't say, so spend is never under-counted."""
    extra = getattr(usage, "model_extra", None) or {}
    cost = extra.get("cost")
    if isinstance(cost, int | float):
        return with_openrouter_fee(float(cost))  # and the fee on the credits it was paid from
    u = Usage(
        input_tokens=usage.input_tokens or 0,
        output_tokens=usage.output_tokens or 0,
        cache_creation_input_tokens=getattr(usage, "cache_creation_input_tokens", 0) or 0,
        cache_read_input_tokens=getattr(usage, "cache_read_input_tokens", 0) or 0,
    )
    return cost_of(u, "unknown")
