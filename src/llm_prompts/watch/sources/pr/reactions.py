"""Add an eyes reaction to the PR comments and reviews a watch reports."""

from __future__ import annotations

from typing import Any

from llm_prompts.config.settings import configured, configured_list
from llm_prompts.config.values.repos import is_own
from llm_prompts.git.network import run_with_retries

EYES_MUTATION = (
    "mutation($id:ID!){addReaction(input:{subjectId:$id,content:EYES})"
    "{clientMutationId}}"
)


def _post(args: list[str]) -> None:
    run_with_retries(["gh", "api", "-X", "POST", *args], capture_output=True, text=True)


def react(
    repo: str, reacted: set[str], ids: list[str], reviews: list[dict[str, Any]]
) -> None:
    """React with eyes to each new comment or review id when enabled for repo.

    Ids are ``i<id>`` for a conversation comment, ``r<id>`` for an inline one
    and ``v<id>`` for a review.
    """
    if not (
        configured("work.eyes_reaction")
        and is_own(repo, configured_list("work.comment_prefix_repos"))
    ):
        return
    nodes = {f"v{review['id']}": review.get("node_id") for review in reviews}
    for item in ids:
        if item in reacted:
            continue
        reacted.add(item)
        if item[0] == "v":
            if nodes.get(item):
                _post(
                    [
                        "graphql",
                        "-f",
                        f"query={EYES_MUTATION}",
                        "-f",
                        f"id={nodes[item]}",
                    ]
                )
            continue
        scope = "issues" if item[0] == "i" else "pulls"
        _post(
            [
                f"repos/{repo}/{scope}/comments/{item[1:]}/reactions",
                "-f",
                "content=eyes",
            ]
        )
