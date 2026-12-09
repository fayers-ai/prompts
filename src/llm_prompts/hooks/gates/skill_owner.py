"""Find the prompt source that owns the skill an edit targets."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from cline_hooks.core.plugin import HookResult

if TYPE_CHECKING:
    from collections.abc import Sequence


def _has_skill(root: Path, name: str) -> bool:
    return any(root.glob(f"*/skills/{name}"))


def skill_owner_block(path: Path, source_dirs: Sequence[Path]) -> HookResult | None:
    """Name the prompt source of another package that owns the skill `path` edits.

    Args:
        path: The edited file, such as ``<pkg>/prompts/shared/skills/<name>/SKILL.md``.
        source_dirs: The installed ``<pkg>/prompts`` dirs, core and overlays.

    Returns:
        A blocking HookResult naming the owning source dir, or None when the path is
        no skill file, its own package holds the skill, or no other one does.
    """
    parts = path.parts
    index = next(
        (
            i
            for i in range(len(parts) - 2, 2, -1)
            if parts[i] == "skills" and parts[i - 2] == "prompts"
        ),
        None,
    )
    if index is None:
        return None
    package, name = parts[index - 3], parts[index + 1]
    own = [Path(*parts[: index - 1])]
    own += [d for d in source_dirs if d.parent.name == package]
    if any(_has_skill(d, name) for d in own):
        return None
    owner = next(
        (d for d in source_dirs if d.parent.name != package and _has_skill(d, name)),
        None,
    )
    if owner is None:
        return None
    return HookResult(
        block=f"Blocked: the skill {name} belongs to the prompt source {owner},"
        f" not {package}."
        " Edit it in that repo, and fork with target set to its checkout."
    )
