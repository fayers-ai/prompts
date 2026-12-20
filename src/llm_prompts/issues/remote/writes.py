"""Write the field values of many issues in few GraphQL requests."""

from __future__ import annotations

import subprocess
import time
from typing import TYPE_CHECKING, Any

from llm_prompts.github import api

if TYPE_CHECKING:
    from collections.abc import Callable

MUTATIONS_PER_CALL = 25
LIMIT_MESSAGE = "Resource limits for this query exceeded"
SECONDARY_MESSAGES = ("secondary rate limit", "secondary limit")
PACE_SECONDS = 1.0
FIRST_WAIT_SECONDS = 60
MAX_WAITS = 4


def _send(chunk: list[tuple[str, list[dict[str, Any]]]]) -> None:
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


def set_many(
    writes: list[tuple[str, list[dict[str, Any]]]],
    sleep: Callable[[float], object] = time.sleep,
) -> None:
    """Set the field values of many issues, ``MUTATIONS_PER_CALL`` to a request.

    ``writes`` holds an issue id and its input values each. Halves the request
    size where GitHub limits it. Pauses between requests only after GitHub has
    limited one.

    Raises:
        CalledProcessError: On any other GraphQL error, or at one mutation.
    """
    size = MUTATIONS_PER_CALL
    start = 0
    waits = 0
    limited = False
    while start < len(writes):
        chunk = writes[start : start + size]
        try:
            _send(chunk)
        except subprocess.CalledProcessError as error:
            if (
                any(message in str(error.stderr) for message in SECONDARY_MESSAGES)
                and waits < MAX_WAITS
            ):
                limited = True
                sleep(FIRST_WAIT_SECONDS * 2**waits)
                waits += 1
                continue
            if LIMIT_MESSAGE not in str(error.stderr) or size == 1:
                raise
            limited = True
            size //= 2
            continue
        start += len(chunk)
        waits = 0
        if limited:
            sleep(PACE_SECONDS)
