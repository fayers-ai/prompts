"""Fetch a local source, retrying once when git rejects its credentials."""

from __future__ import annotations

import re
import subprocess
from typing import TYPE_CHECKING

from llm_prompts.common.cli.display_name import display_name

from .main_sync import run_git

if TYPE_CHECKING:
    from pathlib import Path

_CREDENTIAL_FAILURE = re.compile(
    r"authentication failed|could not read (?:username|password)"
    r"|invalid username or password|terminal prompts disabled"
    r"|permission denied \((?:publickey|keyboard)"
    r"|requested url returned error: 40[13]",
    re.IGNORECASE,
)
AUTH_FETCH_FAILURE = (
    "The pull stage skipped this source because its git credentials were rejected."
)
GITHUB_AUTH_FIX = "Run `gh auth login` then `gh auth setup-git`"
OTHER_AUTH_FIX = "Fix the git credentials for its remote"


def credentials_rejected(fetch: subprocess.CompletedProcess[str]) -> bool:
    """Return whether ``fetch`` failed because git rejected its credentials."""
    return fetch.returncode != 0 and bool(_CREDENTIAL_FAILURE.search(fetch.stderr))


def _auth_fix(repo: Path) -> str:
    remote = run_git(repo, "remote", "get-url", "origin").stdout
    fix = GITHUB_AUTH_FIX if "github.com" in remote else OTHER_AUTH_FIX
    return f"{AUTH_FETCH_FAILURE} {fix}, then rerun `fai-prompts update`."


def fetch_source(
    name: str, repo: Path, fetched: bool
) -> tuple[subprocess.CompletedProcess[str], str]:
    """Fetch ``repo`` unless ``fetched``, retrying once on an auth failure.

    Returns:
        The fetch result and its failure message.
    """
    if fetched:
        return subprocess.CompletedProcess([], 0, "", ""), ""
    args = ("fetch", "--quiet", "--tags", "--force")
    fetch = run_git(repo, *args)
    if credentials_rejected(fetch):
        fetch = run_git(repo, *args)
    error = f"[{display_name(name)}] could not fetch: {fetch.stderr.strip()}"
    if credentials_rejected(fetch):
        error += f"\n[{display_name(name)}] {_auth_fix(repo)}"
    return fetch, error
