"""The conventional commit form a PR title takes where recent commits use it."""

from __future__ import annotations

import json
import re
import subprocess
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

_SCOPE = re.compile(r"^[a-z]+\(([^()\s]+)\)!?:")
_CONVENTIONAL = re.compile(r"^[a-z]+(\([^()\s]+\))?!?: \S")
_KEYWORD = r"(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)"
_ISSUE_REF = re.compile(
    rf"(?:\s*\((?:{_KEYWORD}\s+)?#\d+\)|[,;]?\s*{_KEYWORD}\s+#\d+)\s*$",
    re.IGNORECASE,
)


def strip_issue_refs(title: str) -> str:
    """Drop trailing issue refs from ``title``: ``(#12)`` or ``, closes #12``.

    Returns:
        The title without them.
    """
    while (match := _ISSUE_REF.search(title)) and match.start():
        title = title[: match.start()]
    return title


def _scope_problem(repo: Path, title: str) -> str:
    """Name the canonical scope where ``title`` uses an alias the repo retired.

    ``<repo>/.github/commit-scopes.json`` maps each retired scope to its canonical one:
    ``{"aliases": {"design": "adr"}}``.

    Returns:
        The problem, or "" where the scope is not retired.
    """
    match = _SCOPE.match(title)
    try:
        aliases = json.loads(
            (repo / ".github" / "commit-scopes.json").read_text(encoding="utf-8")
        )["aliases"]
    except (OSError, ValueError, KeyError, TypeError):
        return ""
    if not match or not isinstance(aliases, dict) or match[1] not in aliases:
        return ""
    return f"PR title scope `{match[1]}` is retired. Use `{aliases[match[1]]}`."


def title_problem(repo: Path, title: str) -> str:
    """Return why ``title`` breaks the ``type(scope): subject`` form.

    Return "" where it holds or most of ``repo``'s last 20 commits do not use it.
    """
    if strip_issue_refs(title) != title:
        return "PR title holds an issue number. Put it in the body as `Closes #N`."
    if problem := _scope_problem(repo, title):
        return problem
    if _CONVENTIONAL.match(title):
        return ""
    try:
        log = subprocess.run(
            [
                "/usr/bin/git",
                *("-C", str(repo), "log", "--no-merges", "-n", "20", "--format=%s"),
            ],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        return ""
    subjects = log.splitlines()
    if sum(bool(_CONVENTIONAL.match(s)) for s in subjects) * 2 <= len(subjects):
        return ""
    return (
        f"PR title {title!r} is not a conventional commit."
        " Use the form `type(scope): subject`."
    )
