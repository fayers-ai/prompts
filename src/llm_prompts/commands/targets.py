"""Contribute targets and GitHub remotes."""

from __future__ import annotations

import subprocess
import sys
from typing import TYPE_CHECKING, Any, NamedTuple
from urllib.parse import urlparse

from llm_prompts.common.exit_reason import ExitReason
from llm_prompts.github import api as github_api
from llm_prompts.tools.setup import GIT_TIMEOUT

if TYPE_CHECKING:
    from pathlib import Path


def _prompts_prefix(repo: Path) -> str | None:
    """Return the repo-relative prompts-dir prefix, if exactly one exists.

    Args:
        repo: The local repo checkout path.

    Returns:
        The repo-relative prompts-dir prefix (e.g. "src/llm_prompts/prompts/"),
        trailing slash included, or None if there isn't exactly one match.
    """
    matches = sorted(repo.glob("src/*/prompts"))
    if len(matches) != 1:
        return None
    return f"{matches[0].relative_to(repo).as_posix()}/"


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


def _has_github_remote(repo: Path) -> bool:
    """Check whether a local checkout is a git repo with a github.com remote.

    Args:
        repo: The local repo checkout path.

    Returns:
        True if `git remote -v` succeeds and lists a github.com remote.
    """
    result = subprocess.run(
        ["git", "-C", str(repo), "remote", "-v"],
        check=False,
        capture_output=True,
        text=True,
        timeout=GIT_TIMEOUT,
    )
    return any(
        _is_github_remote_url(line.split()[1])
        for line in result.stdout.splitlines()
        if len(line.split()) >= 2
    )


def _contribute_target(name: str) -> tuple[Path, str]:
    """Resolve the checkout path and repo-relative prompts prefix for a configured tool.

    Args:
        name: The tool to look up in config: a package name such as
            "llm-prompts", or a shipped tool's id such as "memory".

    Returns:
        The local checkout path and the repo-relative prompts-dir prefix
        (e.g. "src/llm_prompts/prompts/"), trailing slash included.
    """
    from llm_prompts.names import HOOKS, MEMORY, PROMPTS
    from llm_prompts.tools.setup import _expand, _is_local_path, _load_config

    by_repo = {t.repo: t.package for t in (PROMPTS, HOOKS, MEMORY)}
    tools = _load_config()
    for wanted in dict.fromkeys((name, by_repo.get(name, name))):
        tool = next((t for t in tools if str(t.get("name", "")) == wanted), None)
        if tool is not None:
            source = str(tool.get("source", ""))
            if not _is_local_path(source):
                print(
                    f"The {name} tool source is not a local path; "
                    "`contribute` requires a local checkout.",
                    file=sys.stderr,
                )
                raise ExitReason("tool_not_local")
            repo = _expand(source)
            prefix = _prompts_prefix(repo)
            if prefix is None:
                print(
                    f"Expected exactly one src/*/prompts directory in {repo}.",
                    file=sys.stderr,
                )
                raise ExitReason("no_prompts_dir")
            return repo, prefix
    print(f"No {name} tool entry found in config.", file=sys.stderr)
    names = [str(tool.get("name", "")) for tool in tools]
    print(f"Configured tools: {', '.join(names)}.", file=sys.stderr)
    match = _tool_named_by_repo(tools, name)
    if match:
        print(f"Did you mean --tool {match}?", file=sys.stderr)
    raise ExitReason("tool_not_configured")


def _tool_named_by_repo(tools: list[dict[str, Any]], repo_name: str) -> str | None:
    """Return the configured tool whose GitHub remote repo is named repo_name."""
    from llm_prompts.tools.setup import _expand, _is_local_path

    for tool in tools:
        source = str(tool.get("source", ""))
        if not _is_local_path(source):
            continue
        parsed = github_api.parse_remote(github_api.base_remote_url(_expand(source)))
        if parsed and parsed[0] == "github.com" and parsed[2] == repo_name:
            return str(tool.get("name", ""))
    return None


class _ContributeTarget(NamedTuple):
    """A resolved contribute target: a configured tool's local checkout."""

    name: str
    repo: Path
    prefix: str


def _contribute_targets(*, allow_empty: bool = False) -> list[_ContributeTarget]:
    """Discover every locally-cloned GitHub tool source with a prompts directory.

    Args:
        allow_empty: Return an empty list instead of exiting when none is found.

    Returns:
        The matching targets, in config order.
    """
    from llm_prompts.tools.setup import _expand, _is_local_path, _load_config

    targets: list[_ContributeTarget] = []
    for tool in _load_config():
        source = str(tool.get("source", ""))
        if not _is_local_path(source):
            continue
        repo = _expand(source)
        prefix = _prompts_prefix(repo)
        if prefix is None:
            continue
        if not _has_github_remote(repo):
            continue
        targets.append(_ContributeTarget(str(tool.get("name", "")), repo, prefix))
    if not targets and not allow_empty:
        print(
            "No locally-cloned GitHub tool sources with a prompts directory "
            "found in config.",
            file=sys.stderr,
        )
        raise ExitReason("no_contribute_targets")
    return targets
