"""Tests for where headless and maintenance-mode install, by what a session checks."""

from __future__ import annotations

import json
import shutil
from typing import TYPE_CHECKING

from fai_core import ConditionKind
from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
from fai_core.definitions.ai.frontends.pi import Pi
import pytest
from support.frontends import new_frontend
from support.install.core_tree import write_tree
from support.install.home import install_into

from llm_prompts import install

if TYPE_CHECKING:
    from pathlib import Path

    from fai_core import Frontend

pytestmark = pytest.mark.usefixtures("bare_tree")

_RULES = {
    "headless.md": "---\nload_when: ui:none\n---\n\n# Headless run\n\nBody.\n",
    "maintenance-mode.md": (
        "---\n"
        "audience: main\n"
        "roles: lead\n"
        'load_when: cwd:{{ setting("work.comment_prefix") }}\n'
        "session_fallback: install\n"
        "---\n"
        "\n"
        '{% if setting("design.adr_review") %}\n'
        "# Maintenance mode\n"
        "\n"
        '{% if "cwd" not in frontend.condition_kinds '
        'and setting("work.comment_prefix") %}\n'
        'Only in `{{ setting("work.comment_prefix") }}` or inside it.\n'
        "{% endif %}\n"
        "{% endif %}\n"
    ),
}
_HEADLESS_HEADING = "# Headless run"
_LIMITING = "`~/maint` or inside it"
_CONDITIONAL = "conditional-rules.json"


def _install(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, frontend: type[Frontend]
) -> Path:
    """Install synthetic headless and maintenance-mode rules, maintenance turned on."""
    home = tmp_path / "home"
    home.mkdir()
    core = tmp_path / "core"
    shutil.copytree(install.prompts_dir("llm_prompts"), core)
    monkeypatch.setattr("llm_prompts.install.prompts_dir", lambda _module: core)
    write_tree(core / "shared" / "rules", _RULES)
    install_into(tmp_path, monkeypatch, frontend, home, [])
    return home


def _enable_maintenance(config_dir: Path) -> None:
    (config_dir / "config.toml").write_text(
        '[design]\nadr_review = true\n[work]\ncomment_prefix = "~/maint"\n',
        encoding="utf-8",
    )


def _text(home: Path, filename: str) -> str:
    return "\n".join(p.read_text(encoding="utf-8") for p in home.rglob(filename))


def _session_conditions(home: Path, rule: str) -> list[str]:
    """Return the conditions ``conditional-rules.json`` lists ``rule`` under."""
    return [
        condition
        for path in home.rglob(_CONDITIONAL)
        for condition, rules in json.loads(path.read_text(encoding="utf-8")).items()
        if rule in rules
    ]


def _pi_like(monkeypatch: pytest.MonkeyPatch, kind: str) -> type[Frontend]:
    return Pi if kind == Pi.name else new_frontend(monkeypatch, like=Pi)


@pytest.mark.parametrize("kind", [Pi.name, "copy"])
def test_headless_loads_only_in_a_session_with_no_ui(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    home = _install(tmp_path, monkeypatch, _pi_like(monkeypatch, kind))

    assert _session_conditions(home, "headless.md") == ["ui:none"]


def test_headless_is_not_installed_where_no_session_can_check_for_a_ui(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = _install(tmp_path, monkeypatch, ClaudeCode)

    assert _HEADLESS_HEADING not in _text(home, "*.md")


@pytest.mark.parametrize("kind", [Pi.name, "copy"])
def test_maintenance_rule_loads_under_its_dir_without_naming_it(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    isolated_config_dir: Path,
    kind: str,
) -> None:
    _enable_maintenance(isolated_config_dir)

    home = _install(tmp_path, monkeypatch, _pi_like(monkeypatch, kind))

    assert "cwd:~/maint" in _session_conditions(home, "maintenance-mode.md")
    rule = _text(home, "maintenance-mode.md")
    assert "# Maintenance mode" in rule
    assert _LIMITING not in rule


@pytest.mark.parametrize("kind", [ClaudeCode.name, "copy-without-cwd"])
def test_maintenance_rule_names_its_dir_where_no_session_can_check_it(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    isolated_config_dir: Path,
    kind: str,
) -> None:
    _enable_maintenance(isolated_config_dir)
    frontend: type[Frontend] = ClaudeCode
    if kind != ClaudeCode.name:
        frontend = new_frontend(
            monkeypatch,
            like=Pi,
            condition_kinds=sorted(Pi.condition_kinds - {ConditionKind.CWD}),
        )

    home = _install(tmp_path, monkeypatch, frontend)

    assert _LIMITING in _text(home, "*.md")
    assert "cwd:~/maint" not in _session_conditions(home, "maintenance-mode.md")
