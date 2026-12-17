"""Write the field values of many issues in few GraphQL requests."""

from __future__ import annotations

from typing import Any

from llm_prompts.github import api

MUTATIONS_PER_CALL = 25


def set_many(writes: list[tuple[str, list[dict[str, Any]]]]) -> None:
    """Set the field values of many issues, ``MUTATIONS_PER_CALL`` to a request.

    ``writes`` holds an issue id and its input values each.
    """
    for start in range(0, len(writes), MUTATIONS_PER_CALL):
        chunk = writes[start : start + MUTATIONS_PER_CALL]
        declared = ", ".join(
            f"$i{n}: ID!, $v{n}: [IssueFieldCreateOrUpdateInput!]!"
            for n in range(len(chunk))
        )
        calls = " ".join(
            f"m{n}: setIssueFieldValue(input: {{issueId: $i{n}, issueFields: $v{n}}})"
            " { clientMutationId }"
            for n in range(len(chunk))
        )
        variables: dict[str, Any] = {}
        for n, (issue_id, values) in enumerate(chunk):
            variables[f"i{n}"] = issue_id
            variables[f"v{n}"] = values
        api.graphql(f"mutation({declared}) {{ {calls} }}", variables)
