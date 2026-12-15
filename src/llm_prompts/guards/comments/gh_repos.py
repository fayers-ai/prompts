"""Find the repos a `gh` issue, PR, review or comment write aims at."""

from __future__ import annotations

from llm_prompts.guards.shell.external_repo import (
    _checkout_repo,
    _command,
    _node_ids,
    _node_repo,
    _repo,
    _writes,
)

gh_command = _command


def gh_write_repos(words: list[str], cwd: str) -> list[str]:
    """Return the repos a `gh` write aims at.

    A GraphQL mutation aims at the repos of its literal node IDs, else at the
    checkout. Any other write aims at its repo, else at the checkout.

    Returns:
        The repos, or an empty list for a call that is no write or has no repo.
    """
    if not _writes(words):
        return []
    if "graphql" in _command(words):
        repos = [r for node_id in _node_ids(words) or [] if (r := _node_repo(node_id))]
        if repos:
            return repos
    repo = _repo(words) or _checkout_repo(cwd)
    return [repo] if repo else []
