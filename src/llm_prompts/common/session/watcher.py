"""The tier code of a model, and the numbers of one maintenance watcher call."""

from __future__ import annotations

import re
from typing import Any

_MODEL_TIERS = ("opus", "sonnet", "haiku")
_GPT_TIER = re.compile(r"gpt-[\d.]+-(luna|terra|sol|astra)$")
_WATCHER_OUTCOMES = ("findings", "clean", "failed", "budget")


def model_tier(model: str) -> str:
    """Return the fixed tier code of ``model``, else "other"."""
    return next(
        (t for t in _MODEL_TIERS if t in model),
        m.group(1) if (m := _GPT_TIER.search(model)) else "other",
    )


def watcher_properties(call: dict[str, Any]) -> dict[str, Any]:
    """Return a watcher call's model tier, outcome code, cost and counts, never text.

    Args:
        call: The call's model, outcome, cost, inputTokens, outputTokens and findings.
    """
    outcome = call.get("outcome")
    return {
        "model_tier": model_tier(str(call.get("model") or "")),
        "outcome": outcome if outcome in _WATCHER_OUTCOMES else "other",
        "cost": round(float(call.get("cost") or 0), 4),
        "input_tokens": int(call.get("inputTokens") or 0),
        "output_tokens": int(call.get("outputTokens") or 0),
        "findings": int(call.get("findings") or 0),
    }
