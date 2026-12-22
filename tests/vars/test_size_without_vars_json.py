"""Tests that the size guard and the size report need no vars.json."""

from __future__ import annotations

import ast
from pathlib import Path
import shutil
from unittest.mock import patch

from fai_core import FrontendCapability
from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
from fai_core.definitions.ai.frontends.pi import Pi
import pytest

from llm_prompts import frontends
from llm_prompts.size import report as size_report
from llm_prompts.size.guard import CHECKED_TARGETS, CheckResult, check
from llm_prompts.size.limits import (
    AGENT_DESCRIPTION_CHARS,
    COLLECTION_BYTES,
    PI_ROLE_PROMPT_BYTES,
    RULE_BYTES,
    SKILL_BODY_BYTES,
    TEMPLATE_RENDERS,
)

_ROOT = Path(__file__).resolve().parents[2]
_PACKAGE = _ROOT / "src" / "llm_prompts"
_SIZE_METRICS = (RULE_BYTES, SKILL_BODY_BYTES, AGENT_DESCRIPTION_CHARS)
_VARS_FILE = "vars.json"


def _check(root: Path, targets: tuple[str, ...] | None = None) -> CheckResult:
    with patch("llm_prompts.size.guard._own_root_dir", return_value=root):
        return check([root], targets)


def _sizes(result: CheckResult) -> dict[tuple[str, str, str], int]:
    return {
        (a.metric, a.target, a.dest_name): a.value
        for a in result.artifacts
        if a.metric in _SIZE_METRICS
    }


def _role_prompts(result: CheckResult) -> set[tuple[str, str]]:
    return {
        (a.target, a.dest_name)
        for a in result.artifacts
        if a.metric == PI_ROLE_PROMPT_BYTES
    }


@pytest.fixture(scope="module")
def shipped_and_bare(
    tmp_path_factory: pytest.TempPathFactory,
) -> tuple[CheckResult, CheckResult]:
    """Check the shipped prompts, and a copy of them with no vars.json."""
    bare = tmp_path_factory.mktemp("bare") / "prompts"
    shutil.copytree(_PACKAGE / "prompts", bare)
    for path in bare.rglob(_VARS_FILE):
        path.unlink()
    return _check(_PACKAGE / "prompts"), _check(bare)


def test_artifacts_keep_their_sizes_without_vars_files(
    shipped_and_bare: tuple[CheckResult, CheckResult],
) -> None:
    shipped, bare = shipped_and_bare

    assert _sizes(bare) == _sizes(shipped)


def test_role_prompts_are_measured_without_vars_files(
    shipped_and_bare: tuple[CheckResult, CheckResult],
) -> None:
    shipped, bare = shipped_and_bare
    role_targets = {
        name
        for name in frontends.names()
        if FrontendCapability.ROLE_BUNDLES in frontends.get(name).capabilities
    }

    assert {target for target, _ in _role_prompts(bare)} == role_targets
    assert _role_prompts(bare) == _role_prompts(shipped)
    assert [a for a in bare.artifacts if a.metric == TEMPLATE_RENDERS] == []


def test_collection_totals_cover_each_target_without_vars_files(
    shipped_and_bare: tuple[CheckResult, CheckResult],
) -> None:
    _, bare = shipped_and_bare

    totals = {a.target for a in bare.artifacts if a.metric == COLLECTION_BYTES}

    assert totals == set(frontends.names())


def _agent_tree(root: Path, agent: str) -> Path:
    files = {
        "shared/rules/r.md": f"agent={agent}\n",
        "shared/skills/grp/SKILL.md": (
            f"---\nname: grp\ndescription: d\n---\n\nagent={agent}\n"
        ),
        "shared/agents/helper.md": (
            f"---\nname: helper\ndescription: For {agent}.\n---\n\nBody.\n"
        ),
    }
    for relative, text in files.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


@pytest.mark.parametrize("target", [Pi.name, ClaudeCode.name])
def test_measured_sizes_count_the_target_name_for_agent(
    tmp_path: Path, target: str
) -> None:
    templated = _agent_tree(tmp_path / "templated", "{{ AGENT }}")
    literal = _agent_tree(tmp_path / "literal", target)

    measured = _sizes(_check(templated, (target,)))

    assert measured == _sizes(_check(literal, (target,)))


def _rule_tree(root: Path, rule_text: str) -> Path:
    rules = root / "shared" / "rules"
    rules.mkdir(parents=True)
    (rules / "own.md").write_text(rule_text, encoding="utf-8")
    return root


def _rule_sizes(base: Path, head: Path) -> dict[str, tuple[int | None, int | None]]:
    rows = size_report.measure(base, head, base_overlays=[], head_overlays=[])
    return {
        target: (row.base, row.head)
        for row in rows
        if row.metric == RULE_BYTES
        for target in row.targets
    }


@pytest.mark.parametrize("base_has_vars", [False, True])
def test_report_compares_each_target_with_a_head_without_vars_files(
    tmp_path: Path, base_has_vars: bool
) -> None:
    base = _rule_tree(tmp_path / "base", "x" * 100)
    head = _rule_tree(tmp_path / "head", "x" * 100)
    if base_has_vars:
        for target in CHECKED_TARGETS:
            (base / target).mkdir()
            (base / target / _VARS_FILE).write_text("{}", encoding="utf-8")

    assert _rule_sizes(base, head) == dict.fromkeys(CHECKED_TARGETS, (101, 101))


def test_report_has_no_base_size_for_a_target_the_base_cannot_render(
    tmp_path: Path,
) -> None:
    broken = CHECKED_TARGETS[-1]
    base = _rule_tree(
        tmp_path / "base",
        f'{{% if AGENT == "{broken}" %}}{{% include "missing.md" %}}{{% endif %}}\n'
        + "x" * 100,
    )
    head = _rule_tree(tmp_path / "head", "x" * 100)

    sizes = _rule_sizes(base, head)

    assert sizes[broken] == (None, 101)
    assert all(sizes[t][0] is not None for t in CHECKED_TARGETS if t != broken)


def _string_constants(source: str) -> list[str]:
    tree = ast.parse(source)
    docstrings = {
        id(node.value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)
    }
    return [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and id(node) not in docstrings
    ]


def test_size_code_names_no_vars_file() -> None:
    offenders = [
        path.name
        for path in sorted((_PACKAGE / "size").rglob("*.py"))
        if any(_VARS_FILE in s for s in _string_constants(path.read_text("utf-8")))
    ]

    assert offenders == []
