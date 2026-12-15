"""The prompt the review agent is given."""

from __future__ import annotations

from pathlib import Path

from llm_prompts.benchmark.agents.claude import ClaudeAdapter
from llm_prompts.install import prompts_dir
from llm_prompts.render.template import render_template

VERDICT_FORMAT = (
    "Start the reply with a line `OUTCOME review`. "
    "Then, on the next line, write exactly "
    "`CLEAN` when there are no findings, "
    "with no numbered finding anywhere in the reply. "
    "Otherwise write the numbered findings."
)
REVIEW_LOOP = Path("shared/skills/pr-review/review-loop.md")
REVIEW_SKILL = Path("shared/skills/pr-review/SKILL.md")
REVIEW_INSTRUCTIONS = Path(".github/instructions/review.instructions.md")


def brief(checkout: Path) -> str:
    """Return the review-loop prompt and the skill's checks, then the repo's rules."""
    root = prompts_dir("llm_prompts")
    vars_path = str(root / ClaudeAdapter.template_name / "vars.json")
    loop, skill = (
        render_template(str(root / path), vars_path, ClaudeAdapter.template_name)
        for path in (REVIEW_LOOP, REVIEW_SKILL)
    )
    checks = skill.partition("## Rules\n")[2].partition("\n## ")[0].strip()
    loop = f"{loop}\n\n{checks}" if checks else loop
    instructions = checkout / REVIEW_INSTRUCTIONS
    return f"{loop}\n\n{VERDICT_FORMAT}" + (
        f"\n\n{instructions.read_text(encoding='utf-8')}"
        if instructions.is_file()
        else ""
    )
