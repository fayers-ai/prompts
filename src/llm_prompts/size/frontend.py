"""What the size guard reads from a frontend definition, never its name."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from fai_core import Capability, InstallKind

from llm_prompts import frontends
from llm_prompts.install import _agent_source_dirs

if TYPE_CHECKING:
    from collections.abc import Iterable


def installs_agents(target: str) -> bool:
    """Say whether a frontend installs subagent definitions.

    Returns:
        True where the definition has an install path for agents.
    """
    return InstallKind.AGENTS in frontends.get(target).install_paths


def has_role_bundles(target: str) -> bool:
    """Say whether a frontend installs a lead prompt plus one prompt per role.

    Returns:
        True where the definition declares the role-bundles capability.
    """
    return Capability.ROLE_BUNDLES in frontends.get(target).capabilities


def role_bundle_targets(targets: Iterable[str]) -> tuple[str, ...]:
    """Pick the targets that install role bundles.

    Returns:
        The role-bundle targets of ``targets``, in order.
    """
    return tuple(t for t in targets if has_role_bundles(t))


def agent_source_dirs(target: str) -> tuple[str, ...]:
    """List a target's subagent source directories, relative to a prompts root.

    Returns:
        The directories of this package's own prompts that the target installs
        agents from, in priority order.
    """
    here = Path()
    return tuple(p.as_posix() for p in _agent_source_dirs(here, [], target))


def role_source_paths(target: str) -> tuple[str, ...]:
    """List the source paths, under a prompts root, that shape role prompts.

    Returns:
        Shared and own rule directories, agent source directories, and the
        target's agent settings files.
    """
    return (
        "shared/rules",
        f"{target}/rules",
        *agent_source_dirs(target),
        f"{target}/agent-models.json",
        f"{target}/agent-additions.json",
    )
