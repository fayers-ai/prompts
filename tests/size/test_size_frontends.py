"""The size guard picks its behaviour from what a frontend definition declares."""

from __future__ import annotations

import ast
import json
from pathlib import Path
from typing import TYPE_CHECKING
from unittest.mock import patch

import fai_core
from fai_core import Frontend, FrontendCapability, InstallKind
import pytest
from support.frontends import new_frontend

from llm_prompts import frontends
from llm_prompts.size import guard
from llm_prompts.size.collection import _agent_bytes, _definition_bytes
from llm_prompts.size.guard import ALLOWANCES_FILENAME, check, check_source
from llm_prompts.size.limits import (
    AGENT_DESCRIPTION_CHARS,
    NO_LONG_LINES,
    PI_ROLE_PROMPT_BYTES,
)
from llm_prompts.size.roles import agent_source_dirs, definition_source_dirs

if TYPE_CHECKING:
    from collections.abc import Callable

ROOT = Path(__file__).resolve().parents[2]
REPORT_TESTS = "tests/test_size_report.py"


def _role_bundles(frontend: type[Frontend]) -> bool:
    return FrontendCapability.ROLE_BUNDLES in frontend.capabilities


def _agents_only(frontend: type[Frontend]) -> bool:
    return InstallKind.AGENTS in frontend.install_paths and not _role_bundles(frontend)


def _neither(frontend: type[Frontend]) -> bool:
    return InstallKind.AGENTS not in frontend.install_paths and not _role_bundles(
        frontend
    )


def _shipped(wanted: Callable[[type[Frontend]], bool]) -> type[Frontend]:
    return next(f for f in frontends.load().values() if wanted(f))


def _write(path: Path, content: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def _make_tree(root: Path) -> None:
    _write(root / "shared" / "rules" / "a.md", "# A\n\nAAA\n")
    _write(
        root / "shared" / "rules" / "b.md",
        "---\nroles: lead\n---\n\n# B\n\nBBB\n",
    )
    _write(
        root / "shared" / "agents" / "helper.md",
        "---\nname: helper\ndescription: Does things.\n---\n\nBody.\n",
    )


def _measured(root: Path, target: str, metric: str) -> set[str]:
    with patch("llm_prompts.size.guard._own_root_dir", return_value=root):
        result = check([root], targets=(target,))
    return {a.dest_name for a in result.artifacts if a.metric == metric}


def test_checked_targets_are_the_registered_frontend_names(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    new = new_frontend(monkeypatch)

    assert sorted(guard.CHECKED_TARGETS) == sorted(frontends.names())
    assert guard.CHECKED_TARGETS.count(new.name) == 1


def test_new_role_bundle_frontend_gets_role_prompts_measured(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    new = new_frontend(monkeypatch, like=_shipped(_role_bundles))
    _make_tree(tmp_path)

    assert _measured(tmp_path, new.name, PI_ROLE_PROMPT_BYTES) == {
        "lead",
        "helper.md",
    }


def test_new_agents_frontend_gets_agent_descriptions_measured(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    new = new_frontend(monkeypatch, like=_shipped(_agents_only))
    _make_tree(tmp_path)

    assert _measured(tmp_path, new.name, AGENT_DESCRIPTION_CHARS) == {"helper.md"}
    assert _measured(tmp_path, new.name, PI_ROLE_PROMPT_BYTES) == set()
    assert _agent_bytes(tmp_path, [], new.name).total > 0


def test_new_frontend_without_agents_gets_no_agent_artifacts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    new = new_frontend(monkeypatch, like=_shipped(_neither))
    _make_tree(tmp_path)

    assert _measured(tmp_path, new.name, AGENT_DESCRIPTION_CHARS) == set()
    assert _measured(tmp_path, new.name, PI_ROLE_PROMPT_BYTES) == set()
    assert _agent_bytes(tmp_path, [], new.name).total == 0


def test_over_budget_rule_write_blocks_for_new_role_bundle_frontend(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    new = new_frontend(monkeypatch, like=_shipped(_role_bundles))
    _make_tree(tmp_path)
    _write(
        tmp_path / ALLOWANCES_FILENAME,
        json.dumps({PI_ROLE_PROMPT_BYTES: {"helper.md": 100}}),
    )
    source = tmp_path / "shared" / "rules" / "b.md"
    content = "---\nroles: lead\n---\n\n# B\n\n" + ("B" * 100 + "\n") * 5

    with patch("llm_prompts.size.guard._own_root_dir", return_value=tmp_path):
        result = check_source(source, content, targets=(new.name,))

    assert not result.passed
    assert [(v.metric, v.dest_name) for v in result.violations] == [
        (PI_ROLE_PROMPT_BYTES, "helper.md")
    ]


@pytest.mark.parametrize("target", frontends.names())
def test_every_shipped_frontend_is_measured_by_what_it_declares(
    tmp_path: Path, target: str
) -> None:
    definition = frontends.get(target)
    _make_tree(tmp_path)

    expected_roles = {"lead", "helper.md"} if _role_bundles(definition) else set()
    expected_agents = {"helper.md"} if _agents_only(definition) else set()
    assert _measured(tmp_path, target, PI_ROLE_PROMPT_BYTES) == expected_roles
    assert _measured(tmp_path, target, AGENT_DESCRIPTION_CHARS) == expected_agents


def test_new_role_bundle_frontend_reads_its_own_agent_dir(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    new = new_frontend(monkeypatch, like=_shipped(_role_bundles))

    assert f"{new.name}/agents" in agent_source_dirs(new.name)


def test_new_role_bundle_frontend_measures_files_in_its_own_agent_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    new = new_frontend(monkeypatch, like=_shipped(_role_bundles))
    _make_tree(tmp_path)
    _write(
        tmp_path / new.name / "agents" / "own.md",
        "---\nname: own\ndescription: Own agent.\n---\n\nBody.\n",
    )

    other = tmp_path / "other"
    _make_tree(other)

    assert "own.md" in _measured(tmp_path, new.name, PI_ROLE_PROMPT_BYTES)
    assert "own.md" in _measured(tmp_path, new.name, NO_LONG_LINES)
    assert (
        _definition_bytes(tmp_path, [], new.name).total
        > _definition_bytes(other, [], new.name).total
    )


def test_definition_dirs_put_overlay_before_base(tmp_path: Path) -> None:
    """An overlay's agent file is measured ahead of the base's, as install picks it."""
    base, overlay = tmp_path / "base", tmp_path / "overlay"
    name = _shipped(_role_bundles).name
    dirs = definition_source_dirs(base, [overlay], name)
    own = base / name / "agents"
    assert dirs.index(overlay / name / "agents") < dirs.index(own)
    assert dirs.index(overlay / "shared" / "agents") < dirs.index(own)


def test_size_report_tests_name_targets_through_core_classes() -> None:
    names = {d.name for d in fai_core.discover()} | set(frontends.names())
    tree = ast.parse((ROOT / REPORT_TESTS).read_text())
    scopes = [*ast.walk(tree)]
    strings = [n.value for n in scopes if isinstance(n, ast.Constant)]
    docs = [
        ast.get_docstring(n, clean=False)
        for n in scopes
        if isinstance(n, ast.Module | ast.ClassDef | ast.FunctionDef)
    ]
    count = sum(s in names for s in strings if isinstance(s, str)) - sum(
        d in names for d in docs
    )

    allowlist = json.loads((ROOT / ".github" / "name-check-allowlist.json").read_text())
    assert count == allowlist.get(REPORT_TESTS, 0)
