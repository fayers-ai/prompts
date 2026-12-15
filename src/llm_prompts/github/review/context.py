"""The PR text and linked issues that the review reads as evidence."""

from __future__ import annotations

from collections.abc import Callable
import json
import re
import subprocess
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

ISSUE_REF = re.compile(r"(?<![\w/])(?:([\w.-]+/[\w.-]+))?#(\d+)\b")

type Gh = Callable[..., str]


def _linked_issues(gh: Gh, path: Path, text: str) -> str:
    """Return each issue the PR text names as ``#N`` or ``owner/repo#N``."""
    shown: list[str] = []
    for repo, number in dict.fromkeys(ISSUE_REF.findall(text or "")):
        repo_args = ["--repo", repo] if repo else []
        try:
            issue = json.loads(
                gh(path, "issue", "view", number, *repo_args, "--json", "title,body")
            )
        except (subprocess.CalledProcessError, ValueError):
            continue
        label = f"{repo}#{number}" if repo else f"#{number}"
        shown.append(f"Linked issue {label}: {issue['title']}\n\n{issue['body']}")
    return "\n\n".join(shown)


def review_context(gh: Gh, path: Path, number: int) -> str:
    """Return the PR title and body, followed by the issues the PR text names."""
    text = json.loads(gh(path, "pr", "view", str(number), "--json", "title,body"))
    context = f"{text['title']}\n\n{text['body']}"
    linked = _linked_issues(gh, path, context)
    return f"{context}\n\n{linked}" if linked else context
