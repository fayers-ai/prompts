"""Run the ``setup`` command."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import argparse

from llm_prompts import cli

from .constants import _MEMORY_TOOL


def run_setup_command(args: argparse.Namespace) -> None:
    """Run the ``setup`` command."""
    from llm_prompts.tools.setup import init_config, run_setup

    if args.init:
        init_config()
    else:
        standalone_before_setup = cli._standalone_tool_envs()
        run_setup(args.tool, dry_run=args.dry_run)
        moved = standalone_before_setup - cli._standalone_tool_envs()
        if moved:
            from llm_prompts.render.manifest import read_manifest

            manifest = read_manifest()
            if manifest:
                cli._reconfigure_agents(manifest, memory_changed=_MEMORY_TOOL in moved)
            if _MEMORY_TOOL in moved:
                cli._restart_memory_service()
