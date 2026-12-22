"""Tests that the ask-codex reviewer text gates on cross-author delegates."""

from __future__ import annotations

from pathlib import Path
import re
from typing import TYPE_CHECKING

from fai_core import ToolRole
from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
from fai_core.definitions.ai.frontends.pi import Pi
import pytest
from support.frontends import new_frontend, render_text
from support.frontends.features_stub import features_stub

from llm_prompts.guards.push.submission import prompt_roots
from llm_prompts.render.core.features import build_features

if TYPE_CHECKING:
    from fai_core import Frontend

_ROOT = Path(__file__).resolve().parents[3]
_SKILL = "skills/ask-codex/SKILL.md"
_SOURCE = _ROOT / "src" / "llm_prompts" / "prompts" / "shared" / _SKILL
_FORK_READER = "as a fork reader with model set"
_CODEX_CLI = "MUST run command -v codex first"

pytestmark = pytest.mark.real_prompts


def _render(frontend: type[Frontend], features: object | None = None) -> str:
    """Render the skill, without backticks."""
    source = _SOURCE.read_text(encoding="utf-8")
    return render_text(source, frontend, features).replace("`", "")


def _fork_reader_frontend(monkeypatch: pytest.MonkeyPatch) -> type[Frontend]:
    """Return a copy of pi whose delegate model is settable only by the fork tool."""
    return new_frontend(monkeypatch, Pi, fork_params=())


def _stub(model_params: tuple[str, ...], *extra: str) -> object:
    """Return features whose fork tool spawns agents with ``model_params``."""
    return features_stub([("fork", ToolRole.SPAWN_AGENT, model_params), *extra])


def test_cross_author_delegates_render_the_fork_reader_and_no_codex_cli(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    frontend = _fork_reader_frontend(monkeypatch)
    text = _render(frontend, _stub(("agent", "model"), "result_fetch"))
    assert _FORK_READER in text
    assert "result_fetch" in text
    assert "codex exec" not in text
    assert "codex login" not in text
    assert "codex run one of its own installed skills" not in text


def test_single_author_frontend_renders_the_codex_cli() -> None:
    text = _render(ClaudeCode)
    assert _CODEX_CLI in text
    assert "codex login" in text
    assert "codex run one of its own installed skills" in text
    assert _FORK_READER not in text


def test_fork_tool_without_the_model_param_renders_the_codex_cli(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    frontend = _fork_reader_frontend(monkeypatch)
    text = _render(frontend, _stub(("name", "task", "role"), "result_fetch"))
    assert _CODEX_CLI in text
    assert _FORK_READER not in text


def test_fork_reader_text_names_no_list_models_command() -> None:
    text = _render(Pi)
    assert _FORK_READER in text
    assert "--list-models" not in text


def test_fork_reader_headings_name_no_frontend(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    features = build_features(Pi, prompt_roots())
    for frontend in (Pi, new_frontend(monkeypatch, Pi)):
        text = _render(frontend, features)
        assert _FORK_READER in text
        headings = [line for line in text.splitlines() if line.startswith("#")]
        for name in (frontend.name, frontend.display_name):
            pattern = re.compile(rf"\b{re.escape(name)}\b", re.IGNORECASE)
            assert not [line for line in headings if pattern.search(line)]


def test_fork_reader_leaves_out_result_fetch_where_the_tool_is_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    frontend = _fork_reader_frontend(monkeypatch)
    text = _render(frontend, _stub(("agent", "model")))
    assert _FORK_READER in text
    assert "result_fetch" not in text


def test_no_template_expression_reads_the_cross_provider_capability() -> None:
    source = _SOURCE.read_text(encoding="utf-8")
    expressions = re.findall(r"\{[{%].*?[%}]\}", source, re.DOTALL)
    assert not [text for text in expressions if "CROSS_PROVIDER_DELEGATES" in text]
