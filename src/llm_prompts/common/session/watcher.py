"""The tier code of a model."""

from __future__ import annotations

import re

_MODEL_TIERS = ("opus", "sonnet", "haiku")
_GPT_TIER = re.compile(r"gpt-[\d.]+-(luna|terra|sol|astra)$")


def model_tier(model: str) -> str:
    """Return the fixed tier code of ``model``, else "other"."""
    return next(
        (t for t in _MODEL_TIERS if t in model),
        m.group(1) if (m := _GPT_TIER.search(model)) else "other",
    )
