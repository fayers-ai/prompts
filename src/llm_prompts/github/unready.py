"""Take a PR out of the merge queue and back to a draft."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

from . import api as github_api
from .contribute import _run_with_retries, first_stderr_line

_GRAPHQL = ["gh", "api", "graphql", "-f"]
_PR_QUERY = (
    "query=query($owner: String!, $name: String!, $number: Int!) { "
    "repository(owner: $owner, name: $name) { pullRequest(number: $number) { "
    "id isDraft autoMergeRequest { enabledAt } mergeQueueEntry { id } } } }"
)
_DEQUEUE = "query=mutation($id: ID!) { dequeuePullRequest(input: {id: $id}) { clientMutationId } }"


def run_unready(repo: Path, number: int, slug: str | None = None) -> int:
    """Take PR ``number`` of ``slug`` (``owner/name``), else of ``repo``'s base repository, out of the merge queue, turn its auto-merge off and make it a draft."""
    owner, name = slug.split("/", 1) if slug else github_api.base_repo(repo)

    def pr_command(verb: str, flag: str) -> list[str]:
        return ["gh", "pr", verb, str(number), "--repo", f"{owner}/{name}", flag]

    def query() -> dict[str, Any]:
        pr: dict[str, Any] = json.loads(
            _run_with_retries(
                [
                    *_GRAPHQL,
                    _PR_QUERY,
                    *("-f", f"owner={owner}", "-f", f"name={name}"),
                    *("-F", f"number={number}"),
                ],
                repo,
            )
        )["data"]["repository"]["pullRequest"]
        return pr

    try:
        pr = query()
        if pr["autoMergeRequest"]:
            _run_with_retries(pr_command("merge", "--disable-auto"), repo)
            pr = query()
        if pr["mergeQueueEntry"]:
            _run_with_retries([*_GRAPHQL, _DEQUEUE, "-f", f"id={pr['id']}"], repo)
        if not pr["isDraft"]:
            _run_with_retries(pr_command("ready", "--undo"), repo)
    except subprocess.CalledProcessError as error:
        print(f"#{number}: not unready ({first_stderr_line(error)})")
        return 1
    print(f"#{number}: draft, out of the merge queue, auto-merge off")
    return 0
