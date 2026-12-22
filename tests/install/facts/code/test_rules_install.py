"""Rule install reads role-bundle files, size limit and dialect from core facts."""

from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import MagicMock, patch

from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
from fai_core.definitions.ai.frontends.codex import Codex
from fai_core.definitions.ai.frontends.kiro import Kiro
from fai_core.definitions.ai.frontends.pi import Pi
import pytest
from support.frontends import new_frontend

from llm_prompts.install import (
    AGENT_CLASSES,
    _install_pi_lead_rules,
    main as install_main,
)
from llm_prompts.render.template import render_template

if TYPE_CHECKING:
    from pathlib import Path

    from fai_core import Frontend

LIMIT_KEY = "project_doc_max_bytes"


def _install(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    copy: type[Frontend],
    like: type[Frontend],
    config: str | None = None,
) -> Path:
    home = tmp_path / "home"
    home.mkdir()
    if config is not None:
        assert copy.mcp_config is not None
        config_file = home / copy.base_path / copy.mcp_config.path
        config_file.parent.mkdir(parents=True)
        config_file.write_text(config, encoding="utf-8")
    if copy.base_dir_env:
        monkeypatch.delenv(copy.base_dir_env, raising=False)
    monkeypatch.setitem(AGENT_CLASSES, copy.name, AGENT_CLASSES[like.name])
    with (
        patch("llm_prompts.install.Path.home", return_value=home),
        patch("llm_prompts.install.shutil.which", return_value=None),
        patch("llm_prompts.install._discover_overlay_paths", return_value=[]),
        patch(
            "llm_prompts.render.manifest.manifest_path",
            return_value=tmp_path / "installed.json",
        ),
    ):
        install_main([copy.name])
    return home


def _rules_dir(home: Path, filename: str) -> Path:
    found = sorted(home.rglob(filename))
    assert found, f"{filename} was not installed under {home}"
    return found[0].parent


def _limit_lines(home: Path) -> list[str]:
    return [
        f"{path}: {line}"
        for path in home.rglob("*")
        if path.is_file()
        for line in path.read_text(encoding="utf-8", errors="ignore").splitlines()
        if line.startswith(LIMIT_KEY)
    ]


def _bundle_stub() -> MagicMock:
    bundle = MagicMock()
    bundle.lead_text.side_effect = lambda delegate, reader, writer: (
        "delegate rule text" if delegate and not reader and not writer else "other"
    )
    bundle.conditional_names.return_value = []
    return bundle


def _rule(tmp_path: Path) -> tuple[Path, Path]:
    rule = tmp_path / "scoped.md"
    rule.write_text(
        '---\npaths: "src/**/*.py"\n---\n\n# Scoped\n\nBody text.\n',
        encoding="utf-8",
    )
    variables = tmp_path / "vars.json"
    variables.write_text("{}", encoding="utf-8")
    return rule, variables


@pytest.mark.usefixtures("core_tree")
def test_full_install_writes_each_role_bundle_file_the_frontend_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    copy = new_frontend(monkeypatch, like=Pi)
    home = _install(tmp_path, monkeypatch, copy, Pi)
    rules = _rules_dir(home, "AGENTS.md")
    for filename in copy.role_bundle_files.values():
        assert (rules / filename).is_file()


def test_lead_rules_use_the_renamed_delegate_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    files = {**Pi.role_bundle_files, "delegate": "AGENTS.sub.md"}
    copy = new_frontend(monkeypatch, like=Pi, role_bundle_files=files)
    agent = MagicMock()
    agent.name = copy.name
    agent.dest_dir.return_value = tmp_path
    with patch("llm_prompts.render.manifest.write_rendered_rules"):
        _install_pi_lead_rules(agent, _bundle_stub())
    assert (tmp_path / "AGENTS.sub.md").read_text() == "delegate rule text"
    assert not (tmp_path / "AGENTS.delegate.md").exists()


@pytest.mark.usefixtures("core_tree")
def test_size_limit_below_the_rules_file_raises_the_config_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    copy = new_frontend(monkeypatch, like=Codex, rules_size_limit=10)
    home = _install(tmp_path, monkeypatch, copy, Codex, config='model = "x"\n')
    rules = _rules_dir(home, "AGENTS.md")
    size = (rules / "AGENTS.md").stat().st_size
    assert copy.mcp_config is not None
    config = (rules / copy.mcp_config.path).read_text(encoding="utf-8")
    values = [
        int(line.split("=")[1])
        for line in config.splitlines()
        if line.startswith(LIMIT_KEY)
    ]
    assert values
    assert values[0] > size


@pytest.mark.usefixtures("core_tree")
def test_size_limit_above_the_rules_file_leaves_the_config_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    copy = new_frontend(monkeypatch, like=Codex, rules_size_limit=10**9)
    home = _install(tmp_path, monkeypatch, copy, Codex, config='model = "x"\n')
    assert _limit_lines(home) == []


@pytest.mark.usefixtures("core_tree")
def test_frontend_without_a_size_limit_gets_no_limit_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    copy = new_frontend(monkeypatch, like=Kiro)
    home = _install(tmp_path, monkeypatch, copy, Kiro)
    assert _limit_lines(home) == []


def test_rule_renders_with_the_native_frontmatter_of_the_dialect(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    copy = new_frontend(monkeypatch, like=ClaudeCode)
    rule, _ = _rule(tmp_path)
    output = render_template(str(rule), copy.name)
    assert output.startswith("---\npaths:\n")


def test_rule_renders_as_the_plain_body_without_a_dialect(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    copy = new_frontend(monkeypatch, like=Codex)
    rule, _ = _rule(tmp_path)
    output = render_template(str(rule), copy.name)
    assert "---" not in output
    assert "Body text." in output


def test_render_rejects_a_target_no_frontend_defines(tmp_path: Path) -> None:
    rule, _ = _rule(tmp_path)
    with pytest.raises(ValueError, match="nope"):
        render_template(str(rule), "nope")
