"""Live Claude client (Messages API via the ``anthropic`` Python SDK).

Request shape follows the claude-api skill for ``claude-opus-5-5`` / ``claude-sonnet-5-5``:

- adaptive thinking (it cannot be disabled on Opus 5.5) and an explicit ``output_config.effort``
  (Opus 5.5 defaults to medium, so it is always set)
- client tools with ``strict: true``; ``tool_choice: auto`` because forced tool choice is rejected on
  these models (the caller names the tool in the prompt and retries once if no call comes back)
- one cache breakpoint after the last system block, so tools + system are cached as one prefix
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

from launchframe_providers.cost import cost_of
from launchframe_providers.hashing import request_hash
from launchframe_providers.llm import LlmRequest, LlmResponse, Usage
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
        last = len(req.system) - 1
        system: list[dict[str, Any]] = [
            {"type": "text", "text": t, **({"cache_control": {"type": "ephemeral"}} if i == last else {})}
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
            "messages": [m.model_dump(mode="json") for m in req.messages],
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
        usage = Usage(
            input_tokens=u.input_tokens or 0,
            output_tokens=u.output_tokens or 0,
            cache_creation_input_tokens=u.cache_creation_input_tokens or 0,
            cache_read_input_tokens=u.cache_read_input_tokens or 0,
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


def _openrouter_cost(usage: Any) -> float:
    """What OpenRouter says the call cost (``usage.cost``, in USD); priced at the dearest tier when it
    doesn't say, so spend is never under-counted."""
    extra = getattr(usage, "model_extra", None) or {}
    cost = extra.get("cost")
    if isinstance(cost, int | float):
        return round(float(cost), 6)
    u = Usage(
        input_tokens=usage.input_tokens or 0,
        output_tokens=usage.output_tokens or 0,
        cache_creation_input_tokens=getattr(usage, "cache_creation_input_tokens", 0) or 0,
        cache_read_input_tokens=getattr(usage, "cache_read_input_tokens", 0) or 0,
    )
    return cost_of(u, "unknown")
