"""Repo and package names, read from the `repos.json` registry that the CI repo syncs."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
from typing import Any

_REGISTRY = json.loads((Path(__file__).parent.parent / "repos.json").read_text("utf-8"))
# Registry packages that are libraries, not installed tools.
_LIBRARIES = frozenset({"fai-core"})
_REPOS: dict[str, str] = {
    entry["package"]: entry["repo"] for entry in _REGISTRY["repos"]
}
OWNER: str = _REGISTRY["owner"]
CI: str = _REGISTRY["ci"]
CI_REPO = f"{OWNER}/{CI}"


def tool_packages(registry: dict[str, Any]) -> tuple[str, ...]:
    """Return the packages of the registry's entries that are tools, not libraries."""
    return tuple(
        entry["package"]
        for entry in registry["repos"]
        if entry["package"] not in _LIBRARIES
    )


TOOLS = tool_packages(_REGISTRY)
REPO_NAMES = (*_REPOS.values(), CI)


def normalize_repo(repo: str) -> str:
    """Return ``repo`` as ``owner/name``, without a scheme, a ``github.com/`` prefix, ``.git`` or trailing ``/``."""
    text = re.sub(
        r"^(https?://)?(www\.)?github\.com/", "", repo.strip(), flags=re.IGNORECASE
    )
    text = re.sub(r"^https?://", "", text, flags=re.IGNORECASE).removesuffix("/")
    return re.sub(r"\.git$", "", text, flags=re.IGNORECASE).removesuffix("/")


def is_fai_repo(repo: str) -> bool:
    """Report whether ``repo`` is one of the fai repos, in any common written form.

    The fai repos are the registry's repos, its CI repo and its shared repo.

    Returns:
        True for a repo of the registry's owner whose name the registry lists.
    """
    owner, _, name = normalize_repo(repo).partition("/")
    names = {n.lower() for n in (*REPO_NAMES, _REGISTRY["shared"])}
    return owner.lower() == OWNER.lower() and name.lower() in names


def repo_url(package: str) -> str:
    """Return the GitHub URL of the repo that holds ``package``.

    Args:
        package: A ``TOOLS`` name.

    Returns:
        The repo's ``https://github.com/...`` URL.
    """
    return f"https://github.com/{OWNER}/{_REPOS[package]}"


def clone_url(package: str) -> str:
    """Return the URL a clone of ``package`` comes from, under ``LLM_PROMPTS_REPO_BASE`` when it is set, as in install.sh."""
    base = os.environ.get("LLM_PROMPTS_REPO_BASE", "").rstrip("/")
    return f"{base or f'https://github.com/{OWNER}'}/{_REPOS[package]}.git"


def ci_url() -> str:
    """Return the GitHub URL of the shared CI repo.

    Returns:
        The CI repo's ``https://github.com/...`` URL.
    """
    return f"https://github.com/{CI_REPO}"
