"""Finds code duplicated by changed Python and TypeScript lines.

Uses the repo's own pylint and jscpd.
"""

from __future__ import annotations

import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from llm_prompts.git.main_sync import run_git
from llm_prompts.guards.quality_eslint import SUFFIXES
from llm_prompts.guards.quality_files import changed_files

_PYLINT_FILES = ("pylintrc", ".pylintrc")
_PAIR = re.compile(r"^==(?P<module>[\w.]+):\[(?P<start>\d+):(?P<end>\d+)\]$")
_HUNK = re.compile(r"^@@ -\S+ \+(?P<start>\d+)(?:,(?P<count>\d+))? @@")
_MIN_LINES = "6"


def _changed_ranges(repo: Path, name: str, base: str) -> list[tuple[int, int]]:
    """Return the line ranges ``name`` adds since ``base``.

    An untracked file counts as all changed.
    """
    tracked = run_git(repo, "ls-files", "--error-unmatch", name).returncode == 0
    if not tracked:
        lines = (repo / name).read_text(encoding="utf-8").count("\n") + 1
        return [(1, lines)]
    diff = run_git(repo, "diff", "-U0", base, "--", name).stdout.splitlines()
    ranges = []
    for line in diff:
        hunk = _HUNK.match(line)
        if hunk:
            start, count = int(hunk["start"]), int(hunk["count"] or 1)
            ranges.append((start, start + max(count, 1) - 1))
    return ranges


def _touches(ranges: list[tuple[int, int]], start: int, end: int) -> bool:
    return any(first <= end and start <= last for first, last in ranges)


def _has_pylint_config(repo: Path) -> bool:
    if any((repo / name).is_file() for name in _PYLINT_FILES):
        return True
    pyproject = repo / "pyproject.toml"
    return pyproject.is_file() and "[tool.pylint" in pyproject.read_text(
        encoding="utf-8"
    )


def _module_path(module: str, tracked: list[str]) -> str:
    """Return the tracked file whose dotted path ends with ``module``."""
    for name in tracked:
        dotted = name.removesuffix(".py").replace("/", ".")
        if dotted == module or dotted.endswith(f".{module}"):
            return name
    return module


def _finding(path: str, start: int, end: int, other: str, kind: str) -> str:
    return (
        f"{path}:{start}: duplicate-code: lines {start}-{end} "
        f"repeat {other} ({kind}). Share the code."
    )


def _python(repo: Path, files: list[str], base: str) -> list[str]:
    pylint = shutil.which("pylint")
    if not pylint or not _has_pylint_config(repo):
        return []
    tracked = sorted(
        {
            *run_git(repo, "ls-files", "*.py").stdout.split(),
            *run_git(
                repo, "ls-files", "--others", "--exclude-standard", "*.py"
            ).stdout.split(),
        }
    )
    ran = subprocess.run(
        [
            pylint,
            "--disable=all",
            "--enable=duplicate-code",
            f"--min-similarity-lines={_MIN_LINES}",
            *tracked,
        ],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )
    ranges = {name: _changed_ranges(repo, name, base) for name in files}
    findings = []
    for block in ran.stdout.split("R0801")[1:]:
        pairs = [m for m in map(_PAIR.match, block.splitlines()) if m]
        places = [
            (_module_path(m["module"], tracked), int(m["start"]), int(m["end"]))
            for m in pairs
        ]
        for path, start, end in places:
            if path in ranges and _touches(ranges[path], start, end):
                others = ", ".join(
                    f"{p}:{s}-{e}"
                    for p, s, e in places
                    if (p, s, e) != (path, start, end)
                )
                findings.append(_finding(path, start, end, others, "pylint"))
    return findings


def _typescript(repo: Path, files: list[str], base: str) -> list[str]:
    jscpd = repo / "node_modules" / ".bin" / "jscpd"
    if not files or not jscpd.is_file():
        return []
    tracked = [
        name
        for name in sorted(
            {
                *run_git(repo, "ls-files").stdout.split(),
                *run_git(
                    repo, "ls-files", "--others", "--exclude-standard"
                ).stdout.split(),
            }
        )
        if name.endswith(SUFFIXES)
    ]
    with tempfile.TemporaryDirectory() as out:
        subprocess.run(
            [
                str(jscpd),
                f"--min-lines={_MIN_LINES}",
                "--reporters=json",
                f"--output={out}",
                "--silent",
                *tracked,
            ],
            cwd=repo,
            capture_output=True,
            text=True,
            check=False,
        )
        report = Path(out) / "jscpd-report.json"
        clones = (
            json.loads(report.read_text(encoding="utf-8"))["duplicates"]
            if report.is_file()
            else []
        )
    ranges = {name: _changed_ranges(repo, name, base) for name in files}
    findings = []
    for clone in clones:
        places = [
            (f["name"], f["start"], f["end"])
            for f in (clone["firstFile"], clone["secondFile"])
        ]
        for path, start, end in places:
            if path in ranges and _touches(ranges[path], start, end):
                other = next(p for p in places if p != (path, start, end))
                findings.append(
                    _finding(
                        path, start, end, f"{other[0]}:{other[1]}-{other[2]}", "jscpd"
                    )
                )
    return findings


def duplicate_findings(
    cwd: str | Path, only: str | Path | None = None, base: str = "HEAD"
) -> list[str]:
    """Return one line per duplicate-code finding on the changed lines.

    The repo is ``cwd``, narrowed to ``only``. Python uses pylint where the repo
    has a pylint config. TypeScript and JavaScript use the repo's local jscpd.
    A language is skipped where its tool is missing or not set up, or nothing changed.
    """
    repo, python = changed_files(cwd, (".py",), only, base)
    _, script = changed_files(cwd, SUFFIXES, only, base)
    return [
        *(_python(repo, python, base) if python else []),
        *_typescript(repo, script, base),
    ]
