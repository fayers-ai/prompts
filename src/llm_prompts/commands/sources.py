"""Prompt sources and the size and extension checks."""

from __future__ import annotations

import contextlib
import io
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from fai_core import InstallKind

from llm_prompts import frontends

if TYPE_CHECKING:
    from llm_prompts.size.guard import Artifact

from llm_prompts import cli


def _get_root_dir() -> Path:
    """Return the llm-prompts package data directory."""
    return cli.prompts_dir("llm_prompts")


def _collect_sources(agent: str) -> dict[str, Path]:
    """Collect source files for an agent, respecting overlay priority.

    Returns a dict mapping destination filename to source path. Overlays
    take priority over shared sources, and agent-specific sources are
    added if they don't exist in shared.
    """
    from llm_prompts.install import (
        _agent_source_dirs,
        _discover_overlay_paths,
        content_subdirs,
    )

    root = cli._get_root_dir()

    with contextlib.redirect_stderr(io.StringIO()):
        overlay_dirs = _discover_overlay_paths()

    sources: dict[str, Path] = {}

    for subdir in content_subdirs(agent):
        # Overlay sources (highest priority)
        for overlay_dir in overlay_dirs:
            overlay_src = overlay_dir / "shared" / subdir
            if overlay_src.is_dir():
                for f in sorted(overlay_src.glob("*.md")):
                    sources.setdefault(f"{subdir}/{f.name}", f)

        # Shared sources
        shared_src = root / "shared" / subdir
        if shared_src.is_dir():
            for f in sorted(shared_src.glob("*.md")):
                sources.setdefault(f"{subdir}/{f.name}", f)

        # Agent-specific sources (only if not in shared)
        agent_src = root / agent / subdir
        if agent_src.is_dir():
            for f in sorted(agent_src.glob("*.md")):
                sources.setdefault(f"{subdir}/{f.name}", f)

        # Overlay agent-specific sources
        for overlay_dir in overlay_dirs:
            overlay_agent_src = overlay_dir / agent / subdir
            if overlay_agent_src.is_dir():
                for f in sorted(overlay_agent_src.glob("*.md")):
                    sources.setdefault(f"{subdir}/{f.name}", f)

    # Skills
    for skill_src in [d / "shared" / "skills" for d in overlay_dirs] + [
        root / "shared" / "skills"
    ]:
        if skill_src.is_dir():
            for skill_dir in sorted(skill_src.iterdir()):
                skill_file = skill_dir / "SKILL.md"
                if skill_file.is_file():
                    sources.setdefault(f"skills/{skill_dir.name}", skill_file)

    # Agents
    frontend = frontends.get(agent)
    if frontend.supports(InstallKind.AGENTS):
        for agents_src in _agent_source_dirs(root, overlay_dirs, agent):
            if agents_src.is_dir():
                for f in sorted(agents_src.glob("*.md")):
                    sources.setdefault(f"agents/{f.name}", f)

    # Extensions and seed files; the last overlay wins, as when installed
    for prompts in [root, *overlay_dirs]:
        own = frontends.source_dir(prompts, frontend)
        if frontend.supports(InstallKind.EXTENSIONS):
            for ext in sorted((own / "extensions").glob("*.ts")):
                sources[f"extensions/{ext.name}"] = ext
        if frontend.supports(InstallKind.SEED_SETTINGS):
            seed_dir = own / "seed"
            for seed in sorted(seed_dir.rglob("*")):
                if seed.is_file():
                    sources[f"seed/{seed.relative_to(seed_dir)}"] = seed

    return sources


def _print_sources(agent: str) -> None:
    """Print source file paths for an agent."""
    sources = _collect_sources(agent)
    if not sources:
        print(f"No sources found for agent '{agent}'.")
        return

    current_section = ""
    for key in sorted(sources):
        section = key.split("/")[0]
        if section != current_section:
            if current_section:
                print()
            print(f"{section}:")
            current_section = section
        print(f"  {sources[key]}")


def _size_guard_roots() -> list[Path]:
    """Return this package's own prompts dir plus every discovered overlay's.

    Used by the `check` subcommand, which measures the full checked union a
    real install would see - unlike the pytest suite, which is confined to
    this package's own root (see `size.guard`'s module docstring).
    """
    from llm_prompts.install import _discover_overlay_paths

    with contextlib.redirect_stderr(io.StringIO()):
        overlay_dirs = _discover_overlay_paths()
    return [cli._get_root_dir(), *overlay_dirs]


def _print_parked_state(artifacts: list[Artifact]) -> None:
    """Print one visibility line per metric with artifacts still over final.

    Args:
        artifacts: Every measured artifact from a `size.guard.check()` run.
    """
    from llm_prompts.size.guard import parked_state_lines

    for line in parked_state_lines(artifacts):
        print(line)


def _cwd_checkout_prompts(roots: list[Path]) -> Path | None:
    """Return the cwd checkout's prompts dir when it is not among `roots`.

    Args:
        roots: The prompts directories being measured.
    """
    for parent in (Path.cwd(), *Path.cwd().parents):
        candidate = parent / "src" / "llm_prompts" / "prompts"
        if candidate.is_dir():
            resolved = [root.resolve() for root in roots]
            return None if candidate.resolve() in resolved else candidate
    return None


def _checkout_dir(root: Path) -> Path:
    """Return the git checkout holding a measured root, or the root itself."""
    root = root.resolve()
    for parent in (root, *root.parents):
        if (parent / ".git").exists():
            return parent
    return root


def _cwd_measured_root(roots: list[Path]) -> Path | None:
    """Return the measured root whose checkout holds the cwd, if any."""
    cwd = Path.cwd().resolve()
    for root in roots:
        if _checkout_dir(root) in (cwd, *cwd.parents):
            return root.resolve()
    return None


def _run_size_check() -> None:
    """Run the prompt-size guard against the full checked union and report."""
    from llm_prompts.size.guard import check as run_size_check
    from llm_prompts.size.guard import format_report

    roots = cli._size_guard_roots()
    print(f"Measuring: {', '.join(str(root) for root in roots)}")
    other = _cwd_checkout_prompts(roots)
    if other is not None:
        print(
            f"Warning: the current directory holds a different llm-prompts checkout ({other}). It is not measured.",
            file=sys.stderr,
        )
    result = run_size_check(roots)
    scope = _cwd_measured_root(roots)
    if scope is None:
        blocking, foreign = result.violations, []
    else:
        blocking = [
            v for v in result.violations if v.source.resolve().is_relative_to(scope)
        ]
        foreign = [v for v in result.violations if v not in blocking]
    print(format_report(blocking, result.declaration_errors))
    for v in foreign:
        owner = next(
            (r for r in roots if v.source.resolve().is_relative_to(r.resolve())), None
        )
        where = _checkout_dir(owner) if owner else "unknown checkout"
        print(f"Warning: not failing, violation in {where}:", file=sys.stderr)
        print(format_report([v]), file=sys.stderr)
    if blocking or result.declaration_errors:
        sys.exit(1)
    _print_parked_state(result.artifacts)
    for line in result.stale:
        print(line)


def _run_extension_factory_check() -> None:
    """Report pi extensions lacking a default factory, summary header or named tool and exit 1 if any."""
    from llm_prompts.pi.extension_factories import (
        find_missing_default_factory,
        find_missing_header_items,
        find_missing_summary_header,
    )

    roots = cli._size_guard_roots()
    missing = find_missing_default_factory(roots)
    unsummarised = find_missing_summary_header(roots)
    unnamed = find_missing_header_items(roots)
    for extension in missing:
        print(f"{extension}: no default factory function")
    for extension in unsummarised:
        print(f"{extension}: missing summary header")
    for line in unnamed:
        print(line)
    if missing or unsummarised or unnamed:
        sys.exit(1)


def _run_template_lint_check() -> None:
    """Report Jinja template lint failures in the core prompts and exit 1 if any."""
    from llm_prompts.render.lint import run_lint

    errors = run_lint()
    for error in errors:
        print(error)
    if errors:
        sys.exit(1)
