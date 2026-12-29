"""GitHub remotes."""

from __future__ import annotations

from urllib.parse import urlparse

from llm_prompts.github import api as github_api


def _is_github_remote_url(url: str) -> bool:
    """Check whether a git remote URL's host is exactly github.com.

    Args:
        url: A single remote URL, either standard (`https://`/`ssh://`) or
            scp-like (`git@github.com:owner/repo.git`).

    Returns:
        True if the URL's host is github.com.
    """
    if "://" in url:
        return urlparse(url).hostname == "github.com"
    host = url.split("@", 1)[-1].split(":", 1)[0]
    return host == "github.com"


def _changelog_url(url: str, tag: str) -> str | None:
    """Return the GitHub page of a remote's CHANGELOG.md at ``tag``, or None for a non-GitHub remote."""
    parsed = github_api.parse_remote(url)
    if not (parsed and _is_github_remote_url(url)):
        return None
    return f"https://github.com/{parsed[1]}/{parsed[2]}/blob/{tag}/CHANGELOG.md"
