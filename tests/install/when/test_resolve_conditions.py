"""Tests for the ``has:`` and ``tool-role:`` forms of ``load_when``."""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING

from fai_core import FrontendCapability, ToolRole
from fai_core.definitions.ai.frontends.antigravity import Antigravity
from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
from fai_core.definitions.ai.frontends.pi import Pi
import pytest
from support.frontends import new_frontend
from support.frontends.features_stub import features_stub

from llm_prompts.install import (
    _parse_roles,
    _passes_gate,
    _validate_rule_conditions,
)
from llm_prompts.install.when.conditions import resolve
from llm_prompts.render.core.features import build_features

if TYPE_CHECKING:
    from pathlib import Path

CWD = "cwd:~/somewhere"
PI_HAS = FrontendCapability.CODE_MODE
PI_LACKS = FrontendCapability.PLAN_MODE


def _rule(load_when: str) -> str:
    return f"---\nload_when: {load_when}\n---\n\nbody\n"


def _rule_file(tmp_path: Path, load_when: str) -> Path:
    path = tmp_path / f"{load_when.replace(':', '-')}.md"
    path.write_text(_rule(load_when), encoding="utf-8")
    return path


def test_a_package_with_a_session_only_condition_fails_install_naming_every_kind(
    tmp_path: Path,
) -> None:
    settings = tmp_path / Pi.name / "settings.json"
    settings.parent.mkdir()
    entry = {"source": "npm:pkg", "load_when": CWD}
    settings.write_text(json.dumps({"packages": [entry]}), encoding="utf-8")

    with pytest.raises(ValueError, match=r"env:.*tool:.*has:.*tool-role:"):
        _validate_rule_conditions(tmp_path, [])


def test_a_rule_needing_a_capability_is_skipped_for_a_frontend_without_it(
    tmp_path: Path,
) -> None:
    rule = _rule_file(tmp_path, f"has:{FrontendCapability.ROLE_BUNDLES.value}")

    assert not _passes_gate(rule, target=ClaudeCode.name)


def test_a_pi_rule_with_no_roles_follows_the_capability_pi_has(
    tmp_path: Path,
) -> None:
    has = _rule_file(tmp_path, f"has:{PI_HAS.value}")
    assert _passes_gate(has, deferred=True, target=Pi.name)
    assert _parse_roles(has.read_text(encoding="utf-8"), "r.md") == frozenset({"core"})

    lacks = _rule_file(tmp_path, f"has:{PI_LACKS.value}")
    assert not _passes_gate(lacks, deferred=True, target=Pi.name)


def test_a_pi_rule_with_a_capability_and_a_session_condition_loads_under_the_session(
    tmp_path: Path,
) -> None:
    text = _rule(f"[has:{PI_HAS.value}, {CWD}]")

    assert _parse_roles(text, "r.md") == frozenset({f"when:{CWD}"})


def test_a_tool_role_holds_for_a_frontend_whose_features_give_the_role(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    role = ToolRole.ASK_QUESTION
    bare = {key: value for key, value in Pi.native_tools.items() if key != role}
    acme = new_frontend(monkeypatch, native_tools=bare)
    condition = [f"tool-role:{role.value}"]
    assert resolve(condition, acme) == (False, None)

    stub = features_stub(tools=[("ask_user", role)])
    monkeypatch.setattr(
        "llm_prompts.render.core.frontend.build_features",
        lambda frontend, roots: (
            stub if frontend is acme else build_features(frontend, roots)
        ),
    )

    assert resolve(condition, acme) == (True, None)
    assert resolve(condition, Antigravity) == (False, None)


def test_an_any_with_a_failed_capability_leaves_the_session_member() -> None:
    condition = [f"any:has:{PI_LACKS.value}|{CWD}"]

    assert resolve(condition, Pi) == (True, CWD)
    assert resolve([f"any:has:{PI_HAS.value}|{CWD}"], Pi) == (True, None)


@pytest.mark.parametrize(
    "item", ["has:", "has:teleport", "tool-role:", "tool-role:fly"]
)
def test_a_capability_or_role_item_with_no_known_value_is_rejected(
    item: str,
) -> None:
    with pytest.raises(ValueError, match=re.escape(item)):
        resolve([item], Pi)


def test_a_copy_that_declares_a_capability_holds_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    acme = new_frontend(monkeypatch, capabilities=Pi.capabilities | {PI_LACKS})

    assert resolve([f"has:{PI_LACKS.value}"], acme) == (True, None)
