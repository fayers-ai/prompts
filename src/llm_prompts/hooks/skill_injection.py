"""Cline-hooks plugin that injects flagged skills as startup blocks."""

from __future__ import annotations

from pathlib import Path
import re
import shlex
import subprocess
import sys

from cline_hooks.core.plugin import HooksPlugin, hookimpl
from cline_hooks.core.protocol import get_protocol
from fai_core import InstallKind

from llm_prompts import frontends
from llm_prompts.guards.session.startup_blocks import StartupBlock

from ..render.manifest import read_manifest

_RELATIVE_PATH = re.compile(r"(?<![\w./])\./")
_SCRIPT_TIMEOUT = 10


def _script_result(skill_dir: Path, command: str, cwd: str | None) -> str | None:
    """Run a skill's script with its arguments in ``cwd``, or return None where it fails."""
    script, *args = shlex.split(command)
    path = skill_dir / script
    if not path.is_file():
        return None
    try:
        run = subprocess.run(
            [sys.executable, str(path), *args],
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=_SCRIPT_TIMEOUT,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return run.stdout.strip() or "Nothing to do."


def _skill_block(skill_dir: Path, cwd: str | None = None) -> StartupBlock | None:
    """Build the startup block for an installed skill, or None where it is not flagged."""
    skill_file = skill_dir / "SKILL.md"
    if not skill_file.is_file():
        return None
    from ..render.skill_owner import metadata_flag, metadata_value
    from ..render.template import split_frontmatter

    split = split_frontmatter(skill_file.read_text(encoding="utf-8"))
    if split is None:
        return None
    frontmatter, body = split
    if not metadata_flag(frontmatter, "inject_at_start"):
        return None
    name = skill_dir.name
    command = metadata_value(frontmatter, "inject_script")

    def render(_: int | None) -> str:
        text = _RELATIVE_PATH.sub(
            lambda _: f"{skill_dir}/",
            body.strip("\n").replace("<base-dir>", str(skill_dir)),
        )
        result = _script_result(skill_dir, command, cwd) if command else None
        return text if result is None else f"{text}\n\nScript result:\n{result}"

    return StartupBlock(
        title=f"skill `{name}`",
        replaces=f"load the `{name}` skill",
        body=render,
        skill=name,
        order=10,
    )


def _live_skill_dir(file: str, frontend: str) -> Path:
    """Return a manifest skill's directory, in the frontend's skills install folder where it holds a copy."""
    path = Path(file)
    if frontend not in frontends.load():
        return path
    from ..install import _get_dirs

    folder = _get_dirs()[frontend].get(InstallKind.SKILLS.value)
    live = folder / path.name if folder else None
    return live if live and live.is_dir() else path


class SkillStartupBlocks(HooksPlugin):
    """Injects each installed skill flagged ``metadata.inject_at_start`` as a startup block."""

    @hookimpl
    def startup_blocks(self, workspace_roots: list[str]) -> list[StartupBlock]:
        """Return a block for each flagged skill installed for the active frontend."""
        spec = get_protocol().frontend_spec
        if spec is None:
            return []
        files = read_manifest().get(spec.name, {}).get("files", [])
        cwd = workspace_roots[0] if workspace_roots else None
        blocks = (_skill_block(_live_skill_dir(file, spec.name), cwd) for file in files)
        return [block for block in blocks if block is not None]
