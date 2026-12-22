"""User-facing label for a source name."""

from __future__ import annotations

_LABELS = {"llm-prompts": "fai-prompts"}


def display_name(name: str) -> str:
    """Return the label to print for the source ``name``."""
    return _LABELS.get(name, name)
