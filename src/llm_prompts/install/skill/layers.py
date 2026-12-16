"""Skill source layering helpers for the install."""

from __future__ import annotations

from typing import TYPE_CHECKING

from llm_prompts.render.template import load_vars

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import Path


def _skill_layers(
    candidate_dirs: Sequence[Path], name: str, gate: Callable[[Path], bool]
) -> list[Path]:
    """List the directories that make up one skill, lowest priority first.

    Args:
        candidate_dirs: Skill parent directories in priority order (first wins).
        name: Skill directory name.
        gate: Predicate a layer holding a ``SKILL.md`` must satisfy.

    Returns:
        The layer directories that exist and pass ``gate``.
    """
    return [
        layer
        for candidate in reversed(candidate_dirs)
        if (layer := candidate / name).is_dir()
        and (not (layer / "SKILL.md").is_file() or gate(layer))
    ]


def _skill_part_files(layers: Sequence[Path]) -> list[Path]:
    """List the part files a skill installs, a later layer overriding an earlier one.

    Args:
        layers: Skill's source directories, lowest priority first.

    Returns:
        The part files to install.
    """
    return list(
        {
            part.relative_to(layer): part
            for layer in layers
            for part in sorted(layer.rglob("*.md"))
            if part.relative_to(layer).as_posix() != "SKILL.md" and part.is_file()
        }.values()
    )


def _builtin_skill_vars(vars_path: Path) -> dict[str, str]:
    """Load a target agent's variables JSON for built-in skill substitution.

    Args:
        vars_path: Variables JSON path.

    Returns:
        Parsed variables mapping, empty if the file is missing.
    """
    if not vars_path.exists():
        return {}
    return load_vars(vars_path)
