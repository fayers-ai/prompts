"""Tests that no vars.json file or loader remains."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from llm_prompts.install import (
    _get_dirs,
    main as install_main,
)
from llm_prompts.render import template
from llm_prompts.render.manifest import manifest_path
from llm_prompts.size.guard import CHECKED_TARGETS

_PACKAGE = Path(__file__).resolve().parents[2] / "src" / "llm_prompts"
_VARS_FILE = "vars.json"


def _string_constants(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docstrings = {
        id(node.value) for node in ast.walk(tree) if isinstance(node, ast.Expr)
    }
    return [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and id(node) not in docstrings
    ]


def test_no_vars_file_or_loader_remains() -> None:
    assert list((_PACKAGE / "prompts").rglob(_VARS_FILE)) == []
    assert not hasattr(template, "load_vars")
    for module in ("install/__init__.py", "render/template.py"):
        constants = _string_constants(_PACKAGE / module)
        assert [s for s in constants if _VARS_FILE in s] == [], module


@pytest.mark.real_prompts
def test_no_frontend_installs_a_core_rule(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("llm_prompts.install.shutil.which", lambda *_a, **_kw: None)
    monkeypatch.setattr("llm_prompts.install._discover_overlay_paths", lambda **_kw: [])

    assert install_main(list(CHECKED_TARGETS)) is None

    assert manifest_path().is_file()
    dirs = _get_dirs()
    for name in CHECKED_TARGETS:
        for rule in dirs[name]["rules"].glob("*.md"):
            assert rule.read_text(encoding="utf-8").strip() == "", rule
