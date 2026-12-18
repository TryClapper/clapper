"""Hard spend cap + cost logging around a live client.

Before each call the worst case (every input token written to cache at the dearest possible model +
the full ``maxTokens`` of output) is added to what the ledger already holds; if that could pass the
cap, the call is refused before it is sent. So the cap is never exceeded. The check and a reservation
of the worst case happen atomically under the ledger lock (:mod:`launchframe_providers.ledger`), so
parallel calls in threads or processes cannot together pass the cap either.
"""

from __future__ import annotations

import math
from datetime import UTC, datetime
from typing import Any

from launchframe_providers.caps import valid
from launchframe_providers.cost import FALLBACK_MODEL, CostEntry, CostSink, dearest, price_of
from launchframe_providers.hashing import stable_stringify
from launchframe_providers.ledger import CapExceededError
from launchframe_providers.llm import LlmClient, LlmRequest, LlmResponse


class BudgetExceededError(RuntimeError):
    def __init__(self, spent_usd: float, worst_case_usd: float, cap_usd: float) -> None:
        super().__init__(
            f"LLM budget cap: spent ${spent_usd:.4f} + worst case ${worst_case_usd:.4f} for this call "
            f"> cap ${cap_usd:.2f}"
        )
        self.spent_usd = spent_usd
        self.worst_case_usd = worst_case_usd
        self.cap_usd = cap_usd


IMAGE_TOKENS = 5000
"""Worst case for one image (the API bills by pixels, about 1,600 tokens at the usual size; generous here)."""


def _strip_images(node: Any) -> tuple[Any, int]:
    """The request with every image's base64 data left out, and how many images there were (their data
    is billed by size in pixels, not by its length as text)."""
    if isinstance(node, list):
        out, n = [], 0
        for x in node:
            y, k = _strip_images(x)
            out.append(y)
            n += k
        return out, n
    if isinstance(node, dict):
        if node.get("type") == "image":
            return {"type": "image"}, 1
        out_d, n = {}, 0
        for key, x in node.items():
            y, k = _strip_images(x)
            out_d[key] = y
            n += k
        return out_d, n
    return node, 0


def estimate_input_tokens(req: LlmRequest) -> int:
    """Conservative estimate: ~3 characters per token over the text, plus a generous allowance per image."""
    body, images = _strip_images(req.model_dump(mode="json", include={"system", "tools", "messages"}))
    return math.ceil(len(stable_stringify(body)) / 3) + images * IMAGE_TOKENS


def worst_case_usd(req: LlmRequest) -> float:
    # a server-side fallback may answer on a dearer model; price the worst case at the fallback tier
    # (Haiku is sent without fallbacks, see anthropic_client)
    p = price_of(req.model) if req.model.startswith("claude-haiku") else dearest(req.model, FALLBACK_MODEL)
    return (estimate_input_tokens(req) * p.cache_write + req.maxTokens * p.output) / 1_000_000


class BudgetedClient:
    def __init__(self, inner: LlmClient, sink: CostSink, cap_usd: float) -> None:
        if not valid(cap_usd):
            raise ValueError(f"budget cap must be a non-negative number, or infinity for off (got {cap_usd})")
        self.inner = inner
        self.sink = sink
        self.cap_usd = cap_usd

    def call(self, req: LlmRequest) -> LlmResponse:
        worst = worst_case_usd(req)
        try:
            # atomic check-and-reserve: parallel calls (threads, processes) can't together pass the cap
            token = self.sink.reserve(worst, self.cap_usd)
        except CapExceededError as e:
            raise BudgetExceededError(e.spent_usd, worst, self.cap_usd) from None
        try:
            res = self.inner.call(req)
        except BaseException:
            self.sink.settle(token, None)
            raise
        meta = req.meta.model_dump(exclude_none=True) if req.meta else {}
        self.sink.settle(
            token,
            CostEntry(
                at=datetime.now(UTC).isoformat(),
                step=req.step,
                promptVersion=req.promptVersion,
                inputHash=res.inputHash,
                model=res.model,
                source=res.source,
                latencyMs=res.latencyMs,
                usage=res.usage,
                costUsd=res.costUsd,
                **meta,
            ),
        )
        return res
