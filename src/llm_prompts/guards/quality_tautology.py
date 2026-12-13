"""Flags changed Python tests whose asserts only repeat a literal the source assigns."""

from __future__ import annotations

import ast
from typing import TYPE_CHECKING

from cline_hooks.quality.file_length import TEST_PATH

from llm_prompts.git.main_sync import run_git

from .quality_files import changed_files

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

_NOT_FOUND = object()


def _literal(node: ast.expr) -> object:
    """Return the value of a literal expression, or ``_NOT_FOUND`` if it is not one."""
    try:
        return ast.literal_eval(node)
    except (ValueError, TypeError, SyntaxError, MemoryError, RecursionError):
        return _NOT_FOUND


def _source_literals(repo: Path) -> dict[str, list[object]]:
    """Return the literals that non-test Python files assign, by name."""
    listed = run_git(
        repo, "ls-files", "--cached", "--others", "--exclude-standard", "--", "*.py"
    ).stdout.splitlines()
    found: dict[str, list[object]] = {}
    for name in sorted(set(listed)):
        if TEST_PATH.search(name):
            continue
        try:
            tree = ast.parse((repo / name).read_text(encoding="utf-8"))
        except (OSError, SyntaxError, ValueError):
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign):
                targets, value = node.targets, node.value
            elif isinstance(node, ast.AnnAssign) and node.value:
                targets, value = [node.target], node.value
            else:
                continue
            literal = _literal(value)
            if literal is _NOT_FOUND:
                continue
            for target in targets:
                if isinstance(target, ast.Name):
                    found.setdefault(target.id, []).append(literal)
    return found


def _is_name_chain(node: ast.expr) -> bool:
    """Return whether ``node`` is a plain name or attribute chain."""
    while isinstance(node, ast.Attribute):
        node = node.value
    return isinstance(node, ast.Name)


def _resolve(node: ast.expr, literals: dict[str, list[object]]) -> list[object]:
    """Return the source literals a name, attribute or constant-key lookup refers to."""
    if isinstance(node, ast.Name):
        return literals.get(node.id, [])
    if isinstance(node, ast.Attribute):
        return literals.get(node.attr, []) if _is_name_chain(node.value) else []
    if isinstance(node, ast.Subscript):
        key = _literal(node.slice)
        if key is _NOT_FOUND:
            return []
        return [
            value[key]
            for value in _resolve(node.value, literals)
            if isinstance(value, dict) and key in value
        ]
    return []


def _repeats_source(test: ast.expr, literals: dict[str, list[object]]) -> bool:
    """Return whether ``test`` only repeats a source literal."""
    if not (
        isinstance(test, ast.Compare)
        and len(test.ops) == 1
        and isinstance(test.ops[0], (ast.Eq, ast.In, ast.NotIn))
    ):
        return False
    op, left, right = test.ops[0], test.left, test.comparators[0]
    for named, other, named_is_left in ((left, right, True), (right, left, False)):
        literal = _literal(other)
        if literal is _NOT_FOUND:
            continue
        for value in _resolve(named, literals):
            a, b = (value, literal) if named_is_left else (literal, value)
            try:
                held = a == b if isinstance(op, ast.Eq) else a in b  # type: ignore[operator]
            except TypeError:
                continue
            if held == (not isinstance(op, ast.NotIn)):
                return True
    return False


def _only_repeats(function: ast.AST, literals: dict[str, list[object]]) -> bool:
    """Return whether every statement is an assert that repeats the source."""
    body = [
        statement
        for statement in function.body  # type: ignore[attr-defined]
        if not (
            isinstance(statement, ast.Expr)
            and isinstance(statement.value, ast.Constant)
        )
    ]
    return bool(body) and all(
        isinstance(statement, ast.Assert) and _repeats_source(statement.test, literals)
        for statement in body
    )


def _tests(tree: ast.Module) -> Iterator[ast.FunctionDef | ast.AsyncFunctionDef]:
    """Yield each ``test*`` function in a module, including methods."""
    for node in ast.walk(tree):
        if isinstance(
            node, (ast.FunctionDef, ast.AsyncFunctionDef)
        ) and node.name.startswith("test"):
            yield node


def tautology_findings(
    cwd: str | Path, only: str | Path | None = None, base: str = "HEAD"
) -> list[str]:
    """Return one line per changed test that only repeats literals its source assigns.

    Empty when the repo is not opted in or nothing changed.
    """
    repo, files = changed_files(cwd, (".py",), only, base)
    tests = [name for name in files if TEST_PATH.search(name)]
    if not tests:
        return []
    literals = _source_literals(repo)
    findings: list[str] = []
    for name in tests:
        try:
            tree = ast.parse((repo / name).read_text(encoding="utf-8"))
        except (OSError, SyntaxError, ValueError):
            continue
        findings.extend(
            f"{name}:{function.lineno}: {function.name} "
            "only checks literals that the source assigns. "
            "Assert on behaviour, or delete the test."
            for function in _tests(tree)
            if _only_repeats(function, literals)
        )
    return findings
