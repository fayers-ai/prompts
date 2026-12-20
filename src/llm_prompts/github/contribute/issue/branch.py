"""The issue number a branch name carries, read with the ``contribute.issue_branch_pattern`` setting."""

from __future__ import annotations

import re

from ....config.settings import configured
from ..body import PrBodyCheckError


class BranchPatternError(PrBodyCheckError):
    """Raised when ``contribute.issue_branch_pattern`` is not a regex with exactly one group."""


def branch_issues(branch: str) -> tuple[int, ...]:
    """Return the issue number the ``contribute.issue_branch_pattern`` setting finds in ``branch``, else none.

    Raises:
        BranchPatternError: When the pattern is not a regex with exactly one group.
    """
    pattern = str(configured("contribute.issue_branch_pattern"))
    if not pattern:
        return ()
    try:
        regex = re.compile(pattern)
    except re.error as error:
        raise BranchPatternError(
            f"contribute.issue_branch_pattern is not a regex: {error}"
        ) from error
    if regex.groups != 1:
        raise BranchPatternError(
            f"contribute.issue_branch_pattern needs exactly one group, found {regex.groups}"
        )
    match = regex.search(branch)
    return (int(match[1]),) if match and (match[1] or "").isdigit() else ()
