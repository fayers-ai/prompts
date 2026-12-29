"""Mark the skill directories fai-prompts installs, and remove the marked ones it no longer installs."""

import json
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path
from typing import Any

from .skill.files import marker_lines, remove, write_marker

COMMANDS_FILE = "skill-commands.json"
# shortcut: installs before the marker file left these unmarked, drop them once no install predates it.
LEGACY_SKILLS = frozenset(
    {
        "git-tidy",
        "llm-prompts-contribute",
        "llm-prompts-edit",
        "llm-prompts-report-issue",
        "llm-prompts-request",
    }
)


def metadata_value(frontmatter_lines: list[str], key: str) -> str | None:
    """Return a skill's ``metadata`` value for ``key``, or None where it is unset."""
    in_metadata = False
    prefix = f"{key}:"
    for line in frontmatter_lines:
        if line.startswith((" ", "\t")):
            if in_metadata and line.strip().startswith(prefix):
                return line.strip().removeprefix(prefix).strip()
        else:
            in_metadata = line.rstrip() == "metadata:"
    return None


def metadata_flag(frontmatter_lines: list[str], key: str) -> bool:
    """Return whether a skill's frontmatter sets ``key: true`` under ``metadata``."""
    return metadata_value(frontmatter_lines, key) == "true"


def write_commands(
    skills_dir: Path,
    skill_mds: list[tuple[str, Path]],
    write: Callable[[Path, str, str], None],
) -> list[str]:
    """Write ``COMMANDS_FILE``, mapping each ``read_when: tool:<command>`` to its skills.

    Args:
        skills_dir: Installed skills directory.
        skill_mds: ``(name, SKILL.md source)`` pairs of the installed skills.
        write: Writes a file's text under a log label.

    Returns:
        ``[COMMANDS_FILE]`` where any skill names a command, else nothing.
        Each command, sorted, maps to its skills in name order, with ``block``
        set where the skill's ``metadata`` sets ``block_command: true``.
    """
    from llm_prompts.install import _conditions, _frontmatter_values

    from .template import split_frontmatter

    found: dict[str, list[dict[str, Any]]] = {}
    for name, skill_md in sorted(skill_mds):
        content = skill_md.read_text(encoding="utf-8")
        block = metadata_flag(
            (split_frontmatter(content) or ([], ""))[0], "block_command"
        )
        for kind, _, command in (
            c.partition(":")
            for c in _conditions(_frontmatter_values(content).get("read_when", []))
        ):
            if kind == "tool":
                found.setdefault(command, []).append({"skill": name, "block": block})
    if not found:
        return []
    write(
        skills_dir / COMMANDS_FILE,
        json.dumps(dict(sorted(found.items())), indent=2) + "\n",
        COMMANDS_FILE,
    )
    return [COMMANDS_FILE]


def claim(dest: Path, managed: set[str], installed: Iterable[str]) -> None:
    """Mark ``dest`` as a skill directory fai-prompts installed, and add it to ``managed``.

    The marker holds the directory name, so a copy under another name is not claimed.
    It also names the ``installed`` files, so the user's own are told apart.
    """
    write_marker(dest, installed)
    managed.add(dest.name)


def prune(
    skills_dir: Path,
    managed: set[str],
    record_change: Callable[[str, str, str], None],
    enabled: bool,
    sources: Sequence[Path] = (),
) -> None:
    """Remove each skill directory in ``skills_dir`` fai-prompts installed but no longer manages.

    The user's own files in one stay.

    Args:
        skills_dir: Directory holding the installed skills.
        managed: Names of the skills installed this run.
        record_change: Records a removal for the end-of-run summary.
        enabled: Whether this run may remove files.
        sources: Skill parent directories this run installed from.
    """
    if not enabled or not skills_dir.is_dir():
        return
    for entry in sorted(skills_dir.iterdir()):
        if entry.name in managed or entry.is_symlink() or not entry.is_dir():
            continue
        owned = marker_lines(entry)[:1] == [entry.name]
        if owned or entry.name in LEGACY_SKILLS:
            remove(entry, record_change, [source / entry.name for source in sources])
