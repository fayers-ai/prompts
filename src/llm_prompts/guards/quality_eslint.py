"""Runs the repo's own eslint config over its changed JavaScript and TypeScript files."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from ..config.settings import configured
from .quality_files import changed_files

SUFFIXES = (".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts")
_CONFIG_PREFIXES = ("eslint.config.", ".eslintrc")
_LIMITS = {
    "complexity": "max_complexity",
    "max-lines-per-function": "max_function_size",
}


def _limit_options(repo: Path, file: str) -> tuple[str, ...]:
    """Return eslint options that set the limit for ``file`` for each size rule the repo config leaves out."""
    text = "".join(
        path.read_text(encoding="utf-8")
        for path in repo.iterdir()
        if path.is_file() and path.name.startswith((*_CONFIG_PREFIXES, "package.json"))
    )
    return tuple(
        option
        for name, setting in _LIMITS.items()
        if name not in text
        for option in (
            "--rule",
            f"{name}: [error, {configured(f'quality.{setting}', repo / file)}]",
        )
    )


def _has_eslint_config(repo: Path) -> bool:
    if any(path.name.startswith(_CONFIG_PREFIXES) for path in repo.iterdir()):
        return True
    package = repo / "package.json"
    return package.is_file() and "eslintConfig" in json.loads(
        package.read_text(encoding="utf-8")
    )


def eslint_findings(
    cwd: str | Path, only: str | Path | None = None, base: str = "HEAD"
) -> list[str]:
    """Return one line per eslint finding in the changed JavaScript and TypeScript files of the repo at ``cwd``, or in ``only``.

    Empty when the repo is not opted in, has no eslint config, the repo has no local eslint or nothing changed.
    """
    repo, files = changed_files(cwd, SUFFIXES, only, base)
    eslint = repo / "node_modules" / ".bin" / "eslint"
    if not files or not eslint.is_file() or not _has_eslint_config(repo):
        return []
    groups: dict[tuple[str, ...], list[str]] = {}
    for file in files:
        groups.setdefault(_limit_options(repo, file), []).append(file)
    return [
        line
        for options, names in groups.items()
        for line in subprocess.run(
            [str(eslint), "--format=unix", *options, *names],
            cwd=repo,
            capture_output=True,
            text=True,
            check=False,
        ).stdout.splitlines()
        if line and ": " in line
    ]
