"""Tests for the runtime fai features and the hook and guard readers of them."""

from __future__ import annotations

import logging
from types import SimpleNamespace
from typing import TYPE_CHECKING
from unittest.mock import patch

from fai_core import Frontend, InstallKind
from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
import pytest
from support.frontends import new_frontend

from llm_prompts.guards.full_read import FullReadGuard
from llm_prompts.guards.push.submission import prompt_roots
from llm_prompts.hooks.reinstall import AutoReinstallPlugin
from llm_prompts.hooks.skill_injection import SkillStartupBlocks
from llm_prompts.hooks.update import notice
from llm_prompts.render.core.features import build_features, runtime_features
from llm_prompts.render.manifest import write_manifest

if TYPE_CHECKING:
    from pathlib import Path

LOGGER = logging.getLogger("test")
RELOAD_TOOL = "reload_now"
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
        f"// Tools: {RELOAD_TOOL}\n// Commands: cmd\n// Features: {PR_FEATURE}",
    )

    features = runtime_features(copy)

    assert features == build_features(copy, prompt_roots())
    assert RELOAD_TOOL in features["tools"]
    assert "cmd" in features["commands"]
    assert PR_FEATURE in features["features"]


def _note(frontend: type[Frontend]) -> str:
    changes = {frontend.name: {"rules": ["git"]}}
    told = notice._told([{"gen": 1, "changes": changes}], 0, frontend.name)
    assert told is not None
    return told[0]


def test_update_notice_names_reload_where_the_frontend_has_that_tool(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    copy = new_frontend(monkeypatch)
    _overlay(monkeypatch, tmp_path, copy, f"// Tools: {RELOAD_TOOL}")

    assert RELOAD_TOOL in _note(copy)


def test_update_notice_asks_for_a_new_session_where_the_frontend_lacks_the_tool(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    copy = new_frontend(monkeypatch)

    assert _note(copy).endswith("Start a new session to load them.")


def _skill(skills: Path, flagged: bool = True) -> Path:
    path = skills / "alpha"
    path.mkdir(parents=True)
    metadata = "metadata:\n  inject_at_start: true\n" if flagged else ""
    (path / "SKILL.md").write_text(
        f'---\nname: alpha\ndescription: demo\n{metadata}---\n\nrun "./x.py"\n',
        encoding="utf-8",
    )
    return path


def test_start_up_skill_is_read_from_the_frontends_skills_install_folder(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    copy = new_frontend(monkeypatch)
    listed = _skill(tmp_path / "host")
    base = tmp_path / "copy"
    env_key = str(copy.base_dir_env)
    monkeypatch.setenv(env_key, str(base))
    installed = _skill(
        copy.install_dirs(tmp_path, {env_key: str(base)})[InstallKind.SKILLS]
    )
    _session(monkeypatch, "llm_prompts.hooks.skill_injection", copy.name)
    monkeypatch.setattr(
        "llm_prompts.hooks.skill_injection.read_manifest",
        lambda: {copy.name: {"files": [str(listed)]}},
    )

    (block,) = SkillStartupBlocks().startup_blocks(["/ws"])

    assert block.body(None) == f'run "{installed}/x.py"'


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


def test_full_read_guard_lets_a_listed_start_up_skill_be_searched(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    copy = new_frontend(monkeypatch, like=ClaudeCode)
    monkeypatch.setenv("CLINE_HOOKS_FRONTEND", copy.name)
    skill = _skill(tmp_path / "skills") / "SKILL.md"

    def searched() -> bool:
        result = FullReadGuard().on_hook(
            "PreShell",
            logger=LOGGER,
            task_id="t",
            command="grep -n run SKILL.md",
            workspace_roots=[str(skill.parent)],
        )
        return result is not None and bool(result.block or result.notes)

    assert searched()
    write_manifest(copy.name, [str(skill)])
    assert not searched()
