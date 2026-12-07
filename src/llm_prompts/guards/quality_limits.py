"""Flags changed code that is too long, duplicated, buried in tests or crowding its folder."""

from __future__ import annotations

import ast
import re
import shutil
import subprocess
from collections.abc import Container
from pathlib import Path, PurePosixPath

from cline_hooks.plugins.file_structure import MAX_FILES_PER_FOLDER

from ..config.settings import configured
from ..git.main_sync import run_git
from .quality_eslint import SUFFIXES as JS_SUFFIXES
from .quality_files import added_lines, changed_files, renamed_from

SOURCE_SUFFIXES = (".py", *JS_SUFFIXES)
TEST_PATH = re.compile(
    r"(^|/)(tests?|__tests__)/|(^|/)test_[^/]*\.py$|_test\.py$|\.(test|spec)\.[cm]?[jt]sx?$"
)
GROWTH_ALLOWANCE = 0.1
_PYLINT_MESSAGE = re.compile(r"^\S+:\d+: R0801 ")
_PYLINT_START = re.compile(r"^\S+:\d+: ")
_PYLINT_END = re.compile(r"^(\*+ Module |-+$|Your code has been rated )")


def _size(path: str, source: str) -> tuple[int, str]:
    """Return the non-import statements of Python ``source``, else its lines, with the unit."""
    if path.endswith(".py"):
        try:
            tree = ast.parse(source)
        except (SyntaxError, ValueError):
            pass
        else:
            return sum(
                isinstance(node, ast.stmt)
                and not isinstance(node, (ast.Import, ast.ImportFrom))
                for node in ast.walk(tree)
            ), "non-import statements"
    return len(source.splitlines()), "lines"


def grown_limit(limit: int) -> int:
    """Return the lines an existing file may grow to, ``GROWTH_ALLOWANCE`` over ``limit``."""
    return int(limit * (1 + GROWTH_ALLOWANCE))


def _base_size(repo: Path, path: str, base: str) -> int | None:
    """Return the size of ``path`` at ``base``, None when it is new."""
    shown = run_git(repo, "show", f"{base}:{path}")
    return None if shown.returncode else _size(path, shown.stdout)[0]


def long_files(repo: Path, files: list[str], base: str) -> list[str]:
    """Flag each new non-test file over the limit, and each existing one the change grew past ``grown_limit``.

    Python files grow by non-import statements.
    """
    old = renamed_from(repo, base)
    sources = {
        name: (repo / name).read_text(encoding="utf-8")
        for name in files
        if not TEST_PATH.search(name)
    }
    return [
        f"{name}: file has {length} lines, over the limit of {limit}, and is new"
        if was is None
        else f"{name}: file has {length} lines, over {grown_limit(limit)}, the limit of {limit}"
        f" plus {GROWTH_ALLOWANCE:.0%} for an existing file, and the change grew it from {was} to {now} {size[1]}"
        for name, source in sources.items()
        if (length := len(source.splitlines()))
        > (limit := int(configured("quality.max_file_lines", repo / name)))
        and (
            (was := _base_size(repo, old.get(name, name), base)) is None
            or (
                length > grown_limit(limit)
                and (now := (size := _size(name, source))[0]) > was
            )
        )
    ]


def _base_file_count(repo: Path, folder: str, base: str) -> int:
    """Return the files directly in ``folder`` at ``base``, 0 when it or ``base`` is missing."""
    listed = run_git(repo, "ls-tree", base, f"{folder}/").stdout.splitlines()
    return sum(line.split()[1] != "tree" for line in listed)


def _file_count(repo: Path, folder: str) -> int:
    """Return the tracked and unignored untracked files directly in ``folder``."""
    listed = run_git(
        repo,
        "ls-files",
        "--cached",
        "--others",
        "--exclude-standard",
        "--",
        f"{folder}/",
    ).stdout.splitlines()
    return sum(PurePosixPath(name).parent.as_posix() == folder for name in set(listed))


def _crowded_folders(repo: Path, files: list[str], base: str) -> list[str]:
    """Flag each non-root folder that a file the change adds takes to the folder limit or past it."""
    renamed = renamed_from(repo, base)
    added = {
        PurePosixPath(name).parent.as_posix()
        for name in files
        if name not in renamed
        and run_git(repo, "cat-file", "-e", f"{base}:{name}").returncode
    }
    counts = {folder: _file_count(repo, folder) for folder in sorted(added - {"."})}
    return [
        f"{folder}: folder has {count} files, at or over the limit of {MAX_FILES_PER_FOLDER}. "
        "Put new files in a short-named area subfolder, and do not move existing files."
        for folder, count in counts.items()
        if count >= MAX_FILES_PER_FOLDER
        and count > _base_file_count(repo, folder, base)
    ]


def _test_heavy(repo: Path, files: list[str], base: str) -> list[str]:
    ratio = int(configured("quality.max_test_ratio", repo))
    counts = added_lines(repo, files, base).items()
    tests = sum(
        max(added - removed, 0)
        for name, (added, removed) in counts
        if TEST_PATH.search(name)
    )
    source = sum(added for name, (added, _) in counts if not TEST_PATH.search(name))
    if (
        source
        and source >= int(configured("quality.min_test_ratio_lines", repo))
        and tests > ratio * source
    ):
        return [f"{tests} test lines for {source} source lines, over {ratio} to 1"]
    return []


def _pylint_duplicates(pylint: str, cwd: Path, files: list[str]) -> list[list[str]]:
    """Return each pylint duplicate-code message in ``files`` under ``cwd`` as its lines."""
    ran = subprocess.run(
        [
            pylint,
            "--disable=all",
            "--enable=duplicate-code",
            "--score=n",
            "--msg-template={path}:{line}: {msg_id} {msg}",
            *files,
        ],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
    )
    messages: list[list[str]] = []
    for line in ran.stdout.splitlines():
        if _PYLINT_START.match(line) or _PYLINT_END.match(line):
            messages.append([])
        if messages:
            messages[-1].append(line)
    return [message for message in messages if _PYLINT_MESSAGE.match(message[0])]


def _module_paths(message: list[str], files: list[str]) -> list[str]:
    """Return the file among ``files`` that each module of a duplicate-code message names."""
    dotted = {name.removesuffix(".py").replace("/", "."): name for name in files}
    found: list[str] = []
    for module in (line[2:].split(":")[0] for line in message if line.startswith("==")):
        found += [
            name
            for path, name in dotted.items()
            if path == module or path.endswith(f".{module}")
        ][:1]
    return found


def _code_lines(text: str, skip: Container[int] = ()) -> list[str]:
    """Return the stripped lines of ``text`` without blank, comment and ``skip`` lines, as pylint compares them."""
    return [
        stripped
        for number, line in enumerate(text.splitlines(), 1)
        if (stripped := line.strip())
        and not stripped.startswith("#")
        and number not in skip
    ]


def _ignored_lines(text: str) -> set[int]:
    """Return the line numbers of the docstrings and imports in Python ``text``, which pylint's duplicate check skips."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return set()
    walked = list(ast.walk(tree))
    docstrings = [
        node.body[0]
        for node in walked
        if isinstance(
            node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
        )
        and ast.get_docstring(node, clean=False) is not None
    ]
    imports = [
        node for node in walked if isinstance(node, (ast.Import, ast.ImportFrom))
    ]
    return {
        number
        for node in (*docstrings, *imports)
        for number in range(node.lineno, (node.end_lineno or node.lineno) + 1)
    }


def _python_lines(text: str) -> list[str]:
    """Return the code lines of Python ``text`` without docstrings and imports."""
    return _code_lines(text, _ignored_lines(text))


def _copies(lines: list[str], block: list[str]) -> int:
    """Return how many times ``block`` appears as consecutive ``lines``."""
    size = len(block)
    return sum(lines[i : i + size] == block for i in range(len(lines) - size + 1))


def _duplicates(repo: Path, files: list[str], base: str) -> list[str]:
    """Return the pylint duplicate-code messages whose modules hold a changed file and show a block some file holds more often than at ``base``, or not in a row as shown, empty when pylint is missing.

    shortcut: Python only through pylint in the repo's .venv or on PATH, no jscpd, upgrade when its report format is verified.
    """
    if not any(name.endswith(".py") for name in files):
        return []
    venv_pylint = repo / ".venv" / "bin" / "pylint"
    pylint = str(venv_pylint) if venv_pylint.is_file() else shutil.which("pylint")
    if not pylint:
        return []
    python = sorted(
        {*run_git(repo, "ls-files", "*.py").stdout.split()}
        | {name for name in files if name.endswith(".py")}
    )
    current = [
        message
        for message in _pylint_duplicates(pylint, repo, python)
        if {*_module_paths(message, python)} & {*files}
    ]
    if not current:
        return []
    old = renamed_from(repo, base)
    texts: dict[str, tuple[list[str], list[str], str]] = {}

    def lines(path: str) -> tuple[list[str], list[str], str]:
        if path not in texts:
            shown = run_git(repo, "show", f"{base}:{old.get(path, path)}")
            text = (repo / path).read_text(encoding="utf-8")
            then = _python_lines("" if shown.returncode else shown.stdout)
            texts[path] = (then, _python_lines(text), text)
        return texts[path]

    def gained(message: list[str], paths: list[str]) -> bool:
        block = _block(message, {path: lines(path)[2] for path in paths}, python)
        for path in paths:
            then, now, _ = lines(path)
            copies = _copies(now, block)
            if not copies or copies > _copies(then, block):
                return True
        return False

    return [
        _named(message, files, python)
        for message in current
        if gained(message, _module_paths(message, python))
    ]


def _ranges(message: list[str], python: list[str]) -> list[tuple[str, int, int]]:
    """Return the file, 0-based start and end line of each module block a duplicate-code message names."""
    return [
        (found[0], int(start), int(end))
        for line in message
        if line.startswith("==") and (found := _module_paths([line], python))
        for start, end in [line.split(":[")[1].rstrip("]").split(":")]
    ]


def _named(message: list[str], files: list[str], python: list[str]) -> str:
    """Return a duplicate-code message's first line, naming its first changed module and that block's first line."""
    ranges = _ranges(message, python)
    header = message[0].split(":")[0]
    if header in files and any(path == header for path, _, _ in ranges):
        return message[0]
    for path, start, _ in ranges:
        if path in files:
            return f"{path}:{start + 1}:{message[0].split(':', 2)[2]}"
    return message[0]


def _block(message: list[str], texts: dict[str, str], python: list[str]) -> list[str]:
    """Return the code lines of the block a duplicate-code message shows, read from the module in ``texts`` whose named lines it shows, without blank, comment, docstring and import lines."""
    shown = _code_lines(
        "\n".join(line for line in message[1:] if not line.startswith("=="))
    )
    for path, start, end in _ranges(message, python):
        source = texts.get(path, "").splitlines()
        if source and _code_lines("\n".join(source[start:end])) == shown:
            outside = {*range(1, start + 1), *range(end + 1, len(source) + 1)}
            return _code_lines(texts[path], _ignored_lines(texts[path]) | outside)
    return shown


def limit_findings(
    cwd: str | Path, only: str | Path | None = None, base: str = "HEAD"
) -> list[str]:
    """Return one line per size, folder, duplication or test-ratio finding in the changed code of the repo at ``cwd``, or in ``only``.

    Empty when the repo is not opted in or nothing changed.
    """
    repo, files = changed_files(cwd, SOURCE_SUFFIXES, only, base)
    if not files:
        return []
    return [
        *long_files(repo, files, base),
        *_crowded_folders(repo, files, base),
        *_test_heavy(repo, files, base),
        *_duplicates(repo, files, base),
    ]
