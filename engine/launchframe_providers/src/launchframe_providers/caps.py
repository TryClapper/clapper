"""The overall spend caps (``LF_LLM_BUDGET_USD``, ``LF_TTS_BUDGET_USD``): dollars over everything in
the ledger, or ``off`` for none. Production runs with ``off`` (decided 2026-12-04: a self-serve product
never stops at a total; each video has its own limit, :mod:`launchframe_jobs.credits`). Development keeps a
number as a safety net for test runs."""

from __future__ import annotations

import math

OFF = ("off", "none", "unlimited")


def cap_from(raw: str | None) -> float | None:
    """The cap a setting gives: ``None`` when it isn't set (live calls refuse to start), infinity for
    ``off``, else its number of dollars."""
    if raw is None or not raw.strip():
        return None
    if raw.strip().lower() in OFF:
        return math.inf
    return float(raw)


def valid(cap: float) -> bool:
    """A cap a budget guard takes: a non-negative number, or infinity (``off``)."""
    return not math.isnan(cap) and cap >= 0
