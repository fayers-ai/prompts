"""Tests for the new-frontend fixture and the render helper."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
from typing import TYPE_CHECKING

from fai_core import FrontendCapability, discover
from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
from fai_core.definitions.ai.frontends.pi import Pi
import pytest

from llm_prompts import frontends
from support.frontends import new_frontend, render_text

if TYPE_CHECKING:
    from collections.abc import Mapping

ROOT = Path(__file__).resolve().parents[3]
ENV_VAR = "LLM_PROMPTS_TEST_FRONTENDS"
_PROBE = (
    "import sys; from llm_prompts import frontends;"
    "c = frontends.get(sys.argv[1]);"
    "print(sorted(c.capabilities, key=str), sys.argv[1] in frontends.names())"
)


def _subprocess_probe(name: str, env: Mapping[str, str]) -> str:
    return subprocess.run(
        [sys.executable, "-c", _PROBE, name],
        check=True,
        capture_output=True,
        text=True,
        cwd=ROOT,
        env=dict(env),
    ).stdout.strip()


def test_copy_is_registered_under_an_unused_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    copy = new_frontend(monkeypatch)
    assert copy.name in frontends.names()
    assert copy.name not in {d.name for d in discover()}


def test_copy_has_the_facts_of_like(monkeypatch: pytest.MonkeyPatch) -> None:
    copy = new_frontend(monkeypatch, like=ClaudeCode)
    found = frontends.get(copy.name)
    assert found.name != ClaudeCode.name
    assert found.formats == ClaudeCode.formats
    assert found.capabilities == ClaudeCode.capabilities
    assert found.native_tools == ClaudeCode.native_tools


def test_override_applies_to_the_copy_only(monkeypatch: pytest.MonkeyPatch) -> None:
    before = Pi.capabilities
    copy = new_frontend(monkeypatch, capabilities=frozenset())
    assert frontends.get(copy.name).capabilities == frozenset()
    assert Pi.capabilities == before


def test_unknown_override_raises_before_registering(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    names_before = frontends.names()
    with pytest.raises((TypeError, ValueError, AttributeError, KeyError)):
        new_frontend(monkeypatch, not_a_frontend_fact=1)
    assert frontends.names() == names_before
    assert ENV_VAR not in os.environ


def test_copy_spec_is_plain_json() -> None:
    spec = frontends.add_copy_spec(
        "",
        "x",
        Pi.name,
        {"capabilities": frozenset({FrontendCapability.CODE_MODE}), "base_path": ".x"},
    )
    assert json.loads(spec) == [
        ["x", Pi.name, {"capabilities": ["code-mode"], "base_path": ".x"}]
    ]


def test_undo_removes_the_copy_and_env_var() -> None:
    with pytest.MonkeyPatch.context() as mp:
        copy = new_frontend(mp)
        assert copy.name in frontends.names()
        assert copy.name in os.environ.get(ENV_VAR, "")
    assert copy.name not in frontends.names()
    assert copy.name not in os.environ.get(ENV_VAR, "")


@pytest.mark.real_io
def test_subprocess_sees_the_copy_with_its_override(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    copy = new_frontend(monkeypatch, capabilities=frozenset())
    out = _subprocess_probe(copy.name, os.environ)
    assert out == "[] True"


def test_render_text_uses_the_frontend_name_and_display_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    copy = new_frontend(monkeypatch)
    text = render_text("{{ AGENT }} {{ frontend.display_name }}", copy)
    assert text == f"{copy.name} {copy.display_name}"


def test_render_text_passes_features_through(monkeypatch: pytest.MonkeyPatch) -> None:
    copy = new_frontend(monkeypatch)
    features = SimpleNamespace(plugin_on=False)
    source = "{% if FEATURES.plugin_on %}on{% else %}off{% endif %}"
    assert render_text(source, copy, features) == "off"
