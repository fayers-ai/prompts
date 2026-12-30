"""Tests for the runtime fai features and the hook reader of them."""

from __future__ import annotations

from typing import TYPE_CHECKING

from support.frontends import new_frontend

from llm_prompts.guards.push.submission import prompt_roots
from llm_prompts.render.core.features import build_features, runtime_features

if TYPE_CHECKING:
    from pathlib import Path

    from fai_core import Frontend
    import pytest

DEMO_TOOL = "demo_tool"
DEMO_FEATURE = "demo-feature"


def _overlay(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    frontend: type[Frontend],
    header: str,
) -> None:
    """Make an overlay prompt root whose entry file for ``frontend`` has ``header``."""
    overlay = tmp_path / "overlay"
    entry = overlay / frontend.name / "extensions" / "entry.ts"
    entry.parent.mkdir(parents=True)
    entry.write_text(f"// Entry.\n{header}\n", encoding="utf-8")
    monkeypatch.setattr(
        "llm_prompts.install._discover_overlay_paths", lambda **_: [overlay]
    )


def test_runtime_features_are_the_built_features_of_the_frontend(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    copy = new_frontend(monkeypatch)
    _overlay(
        monkeypatch,
        tmp_path,
        copy,
        f"// Tools: {DEMO_TOOL}\n// Commands: cmd\n// Features: {DEMO_FEATURE}",
    )

    features = runtime_features(copy)

    assert features == build_features(copy, prompt_roots())
    assert DEMO_TOOL in features["tools"]
    assert "cmd" in features["commands"]
    assert DEMO_FEATURE in features["features"]
