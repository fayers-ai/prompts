"""Read a shared prompt source, and check a Pi copy renders it as Pi does."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from fai_core.definitions.ai.frontends.pi import Pi

from llm_prompts.guards.push.submission import prompt_roots
from llm_prompts.render.core.features import build_features
from support.frontends import new_frontend, render_text

if TYPE_CHECKING:
    from collections.abc import Iterable

    import pytest

_ROOT = Path(__file__).resolve().parents[3]
_SHARED = _ROOT / "src" / "llm_prompts" / "prompts" / "shared"


def shared_source(relative: str) -> str:
    """Return the text of the shared prompt source at ``relative``."""
    return (_SHARED / relative).read_text(encoding="utf-8")


def assert_copy_renders_as_pi(
    monkeypatch: pytest.MonkeyPatch, sources: Iterable[str]
) -> None:
    """Assert a copy of Pi renders each source as Pi does, apart from its names."""
    copy = new_frontend(monkeypatch, Pi)
    features = build_features(Pi, prompt_roots())
    for relative in sources:
        text = shared_source(relative)
        renamed = (
            render_text(text, copy, features)
            .replace(copy.display_name, Pi.display_name)
            .replace(copy.name, Pi.name)
        )
        assert renamed == render_text(text, Pi, features), relative  # ruff: ignore[assert]
