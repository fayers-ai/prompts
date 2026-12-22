"""Find the prompt source that owns the skill an edit targets."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from cline_hooks.core.plugin import HookResult

from llm_prompts.guards.gate import session_frontend
from llm_prompts.render.core.features import session_features

if TYPE_CHECKING:
    from collections.abc import Sequence


def _has_skill(root: Path, name: str) -> bool:
    return any(p.is_file() for p in root.glob(f"*/skills/{name}/SKILL.md"))


def skill_owner_block(path: Path, source_dirs: Sequence[Path]) -> HookResult | None:
    """Name the source the installer takes a skill from, when `path` edits it elsewhere.

    Args:
        path: The edited file, such as ``<pkg>/prompts/shared/skills/<name>/SKILL.md``.
        source_dirs: The installed ``<pkg>/prompts`` dirs, core then overlays in
            priority order.

    Returns:
        A blocking HookResult naming the owning source dir, or None when the path is
        no skill file, its own package holds the skill's ``SKILL.md``, it outranks
        the owner, or no source holds the skill.
    """
    parts = path.absolute().parts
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
    if _has_skill(Path(*parts[: index - 1]), name):
        return None
    ranked = [*source_dirs[1:], *source_dirs[:1]]
    rank = {d.parent.name: i for i, d in reversed(list(enumerate(ranked)))}
    owners = [(i, d) for i, d in enumerate(ranked) if _has_skill(d, name)]
    if not owners or rank.get(package, len(ranked)) <= owners[0][0]:
        return None
    if any(d.parent.name == package for _, d in owners):
        return None
    owner = owners[0][1]
    fork = session_features(session_frontend())["tools"].get("fork")
    where = (
        "fork with target set to its checkout"
        if fork and "target" in fork["params"]
        else "work in a session in that checkout"
    )
    return HookResult(
        block=f"Blocked: the skill {name} belongs to the prompt source {owner},"
        f" not {package}."
        f" Edit it in that repo, and {where}."
    )
