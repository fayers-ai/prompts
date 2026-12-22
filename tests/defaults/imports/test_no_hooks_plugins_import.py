"""llm-prompts runs with cline-hooks' bundled plugins deleted."""

from __future__ import annotations

import ast
from pathlib import Path

from cline_hooks.quality.file_length import MAX_FILE_LINES

import llm_prompts
from llm_prompts.guards.edits.file_structure import MAX_FILES_PER_FOLDER
from llm_prompts.guards.tools import tool_usage
from llm_prompts.guards.worktree.checkout_lock import LOCK_TTL_SECONDS

_SRC = Path(llm_prompts.__file__).parent
_TESTS = _SRC.parent.parent / "tests"
_BUNDLED = "cline_hooks.plugins"


def _imports(path: Path) -> list[str]:
    """Return each module that ``path`` imports, with each name of a from-import."""
    modules: list[str] = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            modules.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            modules.append(node.module)
            modules.extend(f"{node.module}.{alias.name}" for alias in node.names)
    return modules


def _is_bundled(module: str) -> bool:
    return module == _BUNDLED or module.startswith(f"{_BUNDLED}.")


def test_no_file_imports_the_bundled_plugins() -> None:
    offenders = sorted(
        str(path)
        for root in (_SRC, _TESTS)
        for path in root.rglob("*.py")
        if any(_is_bundled(module) for module in _imports(path))
    )
    assert offenders == []


def test_tool_usage_takes_startup_block_from_the_plugin_api() -> None:
    imports = _imports(Path(tool_usage.__file__))
    assert "cline_hooks.plugin_api.StartupBlock" in imports


def test_limits_keep_their_values() -> None:
    assert MAX_FILE_LINES == 400
    assert MAX_FILES_PER_FOLDER == 8
    assert LOCK_TTL_SECONDS == 300
