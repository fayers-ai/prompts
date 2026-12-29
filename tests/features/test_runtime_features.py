"""Tests for the runtime fai features and the hook reader of them."""

from __future__ import annotations

from types import SimpleNamespace
from typing import TYPE_CHECKING
from unittest.mock import patch

import pytest
from support.frontends import new_frontend

from llm_prompts.guards.push.submission import prompt_roots
from llm_prompts.hooks.reinstall import AutoReinstallPlugin
from llm_prompts.render.core.features import build_features, runtime_features

if TYPE_CHECKING:
    from pathlib import Path

    from fai_core import Frontend

DEMO_TOOL = "demo_tool"
PR_FEATURE = "pr-telemetry"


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


def _session(monkeypatch: pytest.MonkeyPatch, module: str, name: str) -> None:
    """Make ``name`` the frontend cline-hooks reports in ``module``."""
    monkeypatch.setattr(
        f"{module}.get_protocol",
        lambda: SimpleNamespace(frontend_spec=SimpleNamespace(name=name)),
    )


def test_runtime_features_are_the_built_features_of_the_frontend(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    copy = new_frontend(monkeypatch)
    _overlay(
        monkeypatch,
        tmp_path,
        copy,
        f"// Tools: {DEMO_TOOL}\n// Commands: cmd\n// Features: {PR_FEATURE}",
    )

    features = runtime_features(copy)

    assert features == build_features(copy, prompt_roots())
    assert DEMO_TOOL in features["tools"]
    assert "cmd" in features["commands"]
    assert PR_FEATURE in features["features"]


@pytest.mark.parametrize("sends_itself", [True, False])
def test_pr_opened_is_sent_unless_the_frontend_sends_it_itself(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, *, sends_itself: bool
) -> None:
    copy = new_frontend(monkeypatch)
    if sends_itself:
        _overlay(monkeypatch, tmp_path, copy, f"// Features: {PR_FEATURE}")
    _session(monkeypatch, "llm_prompts.hooks.reinstall", copy.name)

    with patch("llm_prompts.common.telemetry.send_pr_opened") as sent:
        AutoReinstallPlugin().on_hook(
            "PostToolUse",
            tool_name="execute_command",
            parameters={"command": "gh pr create"},
            tool_result="https://github.com/acme/repo/pull/9\n",
        )

    assert sent.called is not sends_itself
