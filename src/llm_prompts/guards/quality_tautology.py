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
# How ``ast.literal_eval`` input can start, or another target of a chained assignment.
_VALUE_START = (
    r"""(["'0-9([{.+\-]|True|False|None|set[[:space:]]*\(|[rRbBuU]{1,2}["']"""
    r"""|[[:alpha:]_][[:alnum:]_]*[[:space:]]*=([^=]|$))"""
)


def _literal(node: ast.expr) -> object:
    """Return the value of a literal expression, or ``_NOT_FOUND`` if it is not one."""
    try:
        return ast.literal_eval(node)
    except (ValueError, TypeError, SyntaxError, MemoryError, RecursionError):
        return _NOT_FOUND


def _assigning_files(repo: Path, names: set[str]) -> list[str]:
    """Return the Python files with a line that may assign a literal to a name."""
    if not names:
        return []
    # The last branch is an annotation that goes on to the next line.
    assignment = (
        rf"(^|[;:=])[[:space:]]*({'|'.join(sorted(names))})[[:space:]]*"
        rf"((=|:.*=)[[:space:]]*{_VALUE_START}|:.*[[({{|][[:space:]]*$)"
    )
    search = (
        "grep",
        "--no-recurse-submodules",
        "--no-color",
        "--files-with-matches",
        "--extended-regexp",
        f"-e{assignment}",
    )
    # ``--untracked`` leaves out a tracked file that matches an ignore rule.
    return [
        path
        for scope in ((), ("--untracked",))
        for path in run_git(repo, *search, *scope, "--", "*.py").stdout.splitlines()
    ]


def _source_literals(repo: Path, names: set[str]) -> dict[str, list[object]]:
    """Return the literals that non-test Python files assign, by name.

    Only files that may assign a literal to one of ``names`` are parsed.
    """
    found: dict[str, list[object]] = {}
    for name in sorted(set(_assigning_files(repo, names))):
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


def _name(node: ast.expr) -> str | None:
    """Return the source name a name, attribute or constant-key lookup refers to."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr if _is_name_chain(node.value) else None
    if isinstance(node, ast.Subscript) and _literal(node.slice) is not _NOT_FOUND:
        return _name(node.value)
    return None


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


def _sides(test: ast.expr) -> Iterator[tuple[ast.expr, object, bool]]:
    """Yield each side of a comparison that is checked against a literal.

    Each item is the other side, the literal, and whether the other side is left.
    """
    if not (
        isinstance(test, ast.Compare)
        and len(test.ops) == 1
        and isinstance(test.ops[0], (ast.Eq, ast.In, ast.NotIn))
    ):
        return
    left, right = test.left, test.comparators[0]
    for named, other, named_is_left in ((left, right, True), (right, left, False)):
        literal = _literal(other)
        if literal is not _NOT_FOUND:
            yield named, literal, named_is_left


def _repeats_source(test: ast.Compare, literals: dict[str, list[object]]) -> bool:
    """Return whether ``test`` only repeats a source literal."""
    op = test.ops[0]
    for named, literal, named_is_left in _sides(test):
        for value in _resolve(named, literals):
            a, b = (value, literal) if named_is_left else (literal, value)
            try:
                held = a == b if isinstance(op, ast.Eq) else a in b  # type: ignore[operator]
            except TypeError:
                continue
            if held == (not isinstance(op, ast.NotIn)):
                return True
    return False


def _comparisons(function: ast.AST) -> list[ast.Compare]:
    """Return the asserted comparisons of a function that only holds such asserts.

    Empty when any statement is not an assert that could repeat the source.
    """
    comparisons: list[ast.Compare] = []
    for statement in function.body:  # type: ignore[attr-defined]
        if isinstance(statement, ast.Expr) and isinstance(
            statement.value, ast.Constant
        ):
            continue
        if not (
            isinstance(statement, ast.Assert)
            and any(_name(named) for named, _, _ in _sides(statement.test))
        ):
            return []
        comparisons.append(statement.test)  # type: ignore[arg-type]
    return comparisons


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
    candidates: list[
        tuple[str, ast.FunctionDef | ast.AsyncFunctionDef, list[ast.Compare]]
    ] = []
    for name in tests:
        try:
            tree = ast.parse((repo / name).read_text(encoding="utf-8"))
        except (OSError, SyntaxError, ValueError):
            continue
        candidates.extend(
            (name, function, comparisons)
            for function in _tests(tree)
            if (comparisons := _comparisons(function))
        )
    literals = _source_literals(
        repo,
        {
            asserted
            for _, _, comparisons in candidates
            for comparison in comparisons
            for named, _, _ in _sides(comparison)
            if (asserted := _name(named))
        },
    )
    return [
        f"{name}:{function.lineno}: {function.name} "
        "only checks literals that the source assigns. "
        "Assert on behaviour, or delete the test."
        for name, function, comparisons in candidates
        if all(_repeats_source(comparison, literals) for comparison in comparisons)
    ]
