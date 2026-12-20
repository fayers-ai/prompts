"""The settings of the ``[contribute]`` table that hold a pattern."""

from __future__ import annotations

CONTRIBUTE_SETTINGS = (
    (
        "contribute",
        "issue_branch_pattern",
        r"(?:^|/)issue-(\d+)(?:$|[-/])",
        (
            "Regex with one capture group that finds the issue number in a branch name."
            " contribute sync adds `Closes #N` to the body of a PR it opens"
            " for a matching branch. An empty value turns it off."
        ),
    ),
)
