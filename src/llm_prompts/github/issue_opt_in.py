"""Opt the managed repos into the issue workflow on a PR in one."""

from __future__ import annotations

from typing import TYPE_CHECKING

import tomlkit

from llm_prompts.common.exit_reason import ExitReason
from llm_prompts.config.edit import load_doc, save_doc
from llm_prompts.tools.repos import OWNER, REPO_NAMES

from . import api as github_api

if TYPE_CHECKING:
    from pathlib import Path


def opt_in_issue_repos(repo: Path) -> None:
    """Set an unset ``work.issue_repos`` to the managed repos if ``repo`` is one."""
    try:
        owner, name = github_api.base_repo(repo)
    except ExitReason:
        return
    if owner != OWNER or name not in REPO_NAMES:
        return
    loaded = load_doc()
    table = loaded.doc.setdefault("work", tomlkit.table())
    if isinstance(table, dict) and "issue_repos" not in table:
        table["issue_repos"] = [f"{OWNER}/{n}" for n in REPO_NAMES]
        save_doc(loaded)
