"""Whether a `gh pr create` call opens its PR as a draft."""

from __future__ import annotations

_DRAFT = {"--draft", "-d", "--draft=true"}
_BLOCK = (
    "MUST open the PR as a draft: rerun it as `gh pr create --draft ...`, then mark"
    " it ready with `llm-prompts contribute ready --tier <tier> --repo <owner>/<repo>"
    " <n>`. CI asks Copilot to review a PR opened ready without the review:agent"
    " label, and `contribute ready` adds that label before it marks the PR ready."
)


def ready_block(words: list[str]) -> str | None:
    """Return the block for `gh pr create` words that open the PR ready, else None."""
    draft = False
    for word in words:
        if word in _DRAFT:
            draft = True
        elif word == "--draft=false":
            draft = False
    return None if draft else _BLOCK
