"""PR body checks for ``contribute`` commands on a GitHub repo outside the configured tools."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

    from llm_prompts.github.contribute import BodyReport

_OPTIONAL_SECTIONS = ("Dependencies", "Issues")


def pr_template_or_empty(checkout: Path, base: str) -> str:
    """Return the PR template on ``base``, or empty when it has none."""
    from llm_prompts.github import contribute

    try:
        return contribute.pr_template(checkout, base)
    except contribute.PrBodyCheckError:
        return ""


def body_report(checkout: Path, base: str, template: str, body: str) -> BodyReport:
    """Check ``body`` with the PR body checker on ``base``, else against every non-optional ``template`` section."""
    from llm_prompts.github import contribute

    read = contribute._base_reader(checkout, base)
    try:
        read(contribute._PR_LIMITS_PATH)
        read(contribute._PR_CHECKER_PATH)
    except contribute.PrBodyCheckError:
        filled = contribute._sections(body)
        return contribute.BodyReport(
            [
                heading
                for heading in contribute._sections(template)
                if heading not in _OPTIONAL_SECTIONS and not filled.get(heading)
            ],
            "<!--" in body,
        )
    return contribute.check_pr_body(read, template, body)
