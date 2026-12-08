"""The live state of a PR by another author."""

from __future__ import annotations

from typing import TYPE_CHECKING

from llm_prompts.watch.core.source import WatchError
from llm_prompts.watch.sources.github_pr import GithubPrSource

if TYPE_CHECKING:
    from collections.abc import Mapping


def _next_actor(fields: Mapping[str, str]) -> str:
    """Name who acts next on a PR with the watch ``fields``, and what they do.

    Returns:
        The actor and action.
    """
    reviewable = fields["approved"] != "true" and "review:" in fields["labels"]
    steps = [
        (fields["state"] != "OPEN", f"nobody, the PR is {fields['state'].lower()}"),
        (fields["ci"] in {"fail", "cancelled"}, "the author fixes CI"),
        (fields["conflicts"] == "true", "the author rebases it"),
        (fields["draft"] == "true", "the author marks it ready"),
        (fields["ci"] == "approval", "a reviewer approves the workflow run"),
        (fields["ci"] == "stuck", "the author reruns the stuck job"),
        (fields["ci"] == "pending", "CI finishes"),
        (reviewable, "a reviewer approves it"),
        (fields["auto_merge"] == "true", "the merge queue merges it"),
    ]
    return next((text for hit, text in steps if hit), "the author turns on auto-merge")


def foreign_pr_report(slug: str, number: int) -> str:
    """Say that PR ``number`` of ``slug`` is not the user's, with its live state.

    Returns:
        The refusal, the PR's live state and who acts next.
    """
    refusal = f"#{number}: not one of your open PRs"
    try:
        fields = GithubPrSource(slug, number, None).poll()
    except WatchError as error:
        return f"{refusal} (live state unavailable: {error})"
    return (
        f"{refusal}\n#{number}: {'draft' if fields['draft'] == 'true' else 'ready'}, "
        f"auto-merge {'on' if fields['auto_merge'] == 'true' else 'off'}, "
        f"CI {fields['ci']}, labels {fields['labels'] or 'none'}, "
        f"{'approved' if fields['approved'] == 'true' else 'not approved'}. "
        f"Next: {_next_actor(fields)}"
    )
