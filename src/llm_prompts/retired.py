"""Remove skill directories that llm-prompts no longer ships, whatever the manifest holds."""

import shutil
from pathlib import Path

RETIRED_SKILLS = frozenset(
    {
        "git-tidy",
        "llm-prompts-contribute",
        "llm-prompts-edit",
        "llm-prompts-report-issue",
        "llm-prompts-request",
    }
)


def prune_skills(skills_dir: Path, managed: set[str]) -> set[str]:
    """Delete each retired skill directory in ``skills_dir`` that is not managed.

    Args:
        skills_dir: Directory holding the installed skills.
        managed: Names of the skills installed this run.

    Returns:
        ``managed``, unchanged.
    """
    for name in RETIRED_SKILLS - managed:
        if (retired := skills_dir / name).is_dir():
            shutil.rmtree(retired)
    return managed
