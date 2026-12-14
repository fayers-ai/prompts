"""Every test function checks something: the code-rules skill relies on this."""

from __future__ import annotations

import ast
from pathlib import Path

_TESTS = Path(__file__).parents[1]
_CHECK_CALLS = ("raises", "warns", "fail", "skip", "xfail", "importorskip")


def _checks(func: ast.AST) -> bool:
    for node in ast.walk(func):
        if isinstance(node, ast.Assert):
            return True
        if isinstance(node, ast.Call):
            name = getattr(node.func, "attr", getattr(node.func, "id", ""))
            if (
                name.startswith(("assert", "_assert", "check", "_check"))
                or name in _CHECK_CALLS
            ):
                return True
    return False


def _unchecked(source: str) -> list[str]:
    return [
        node.name
        for node in ast.walk(ast.parse(source))
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name.startswith("test_")
        and not _checks(node)
    ]


def test_unchecked_names_a_test_with_no_assertion() -> None:
    source = (
        "def test_a():\n    assert 1\n"
        "def test_b():\n    run()\n"
        "def test_c():\n    with pytest.raises(ValueError):\n        run()\n"
    )

    assert _unchecked(source) == ["test_b"]


def test_every_repo_test_asserts_something() -> None:
    found = {
        f"{path.relative_to(_TESTS)}::{name}": None
        for path in _TESTS.rglob("test_*.py")
        for name in _unchecked(path.read_text(encoding="utf-8"))
    }

    assert not found, f"Add an assertion to each of these tests: {sorted(found)}"
