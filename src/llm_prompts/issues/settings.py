"""The settings of the issue priority score."""

ISSUE_SETTINGS = (
    (
        "issues",
        "priority_score",
        (),
        (
            "Owners (GitHub org or user logins) whose issues get a priority score"
            " from `fai-prompts issue score`."
            " Raw `gh` issue creation in their repos is blocked."
        ),
    ),
)
"""The table, key, default and description of each setting."""
