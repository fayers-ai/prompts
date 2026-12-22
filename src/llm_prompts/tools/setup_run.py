"""Steps of ``setup.run_setup``, reached through ``setup`` so patches of its names apply."""

from __future__ import annotations

from llm_prompts.common.cli.display_name import display_name

import sys
from collections.abc import Collection, Mapping
from typing import Any

from ..common.exit_reason import ExitReason, Reason
from .. import telemetry_core
from . import setup
from .env.plugin_load import report_installed


def force_names(
    tools: list[dict[str, Any]],
    tool_filter: str | None,
    force_reinstall: set[str] | None,
    package_names: Mapping[str, str],
) -> set[str]:
    """Return the package names whose change forces a full reinstall."""
    force_reinstall = force_reinstall or set()
    if tool_filter:
        force_reinstall = {str(tools[0]["name"])}
    return {package_names.get(n, n) for n in force_reinstall}


def prepare_tools(tool_filter: str | None, dry_run: bool) -> list[dict[str, Any]]:
    """Clone missing tools, check their paths and return the configured tools."""
    tools = setup._load_config()

    from . import clones

    pending = clones.clone_missing(tools, dry_run=dry_run)
    errors = setup._validate_paths(
        [tool for tool in tools if tool["name"] not in pending]
    )
    if errors:
        for err in errors:
            print(err, file=sys.stderr)
        raise ExitReason("invalid_tool_paths")
    clones.block_on_installed_edits(tools, dry_run=dry_run)
    if clones.migrate(tools, dry_run=dry_run):
        tools = setup._load_config()
    if dry_run:
        tools = [
            {**tool, "source": setup._clone_source(str(tool["name"]))}
            if setup._extract_git_url(str(tool["source"]))
            else tool
            for tool in tools
        ]

    setup._require_uv()
    if tool_filter and tool_filter not in {str(tool["name"]) for tool in tools}:
        print(f"No tool named '{tool_filter}' in config.", file=sys.stderr)
        raise ExitReason("tool_not_configured")
    return tools


def try_upgrade(env: Any, changed_local: Any) -> tuple[bool, bool]:
    """Upgrade the env in place, and return whether a full install is needed and whether it changed."""
    name = env.name
    changed = False
    print(f"\n[{display_name(name)}] {' '.join(env.upgrade_cmd)}")
    result = setup.run_keeping_scripts(setup._uv_tools_dir() / name, env.upgrade_cmd)
    if result.returncode != 0:
        print(result.stdout, end="")
        print(f"[{display_name(name)}] Upgrade failed, falling back to full install...")
        return True, changed
    if changed_local or "Nothing to upgrade" not in result.stderr:
        print(result.stdout, end="")
        changed = True
    needs_install = setup._has_drifted(env)
    if needs_install:
        print(
            f"[{display_name(name)}] Missing members or scripts, running full install..."
        )
    return needs_install, changed


def held_fetches(
    tools: list[dict[str, Any]],
    hold: Collection[str],
    package_names: Mapping[str, str],
) -> list[str]:
    """Return the held sources that a full install would fetch."""
    git_dependencies = set(setup._git_dependencies(tools)) - set(package_names.values())
    return sorted(n for n in hold if setup._canonical_name(n) in git_dependencies)


def hold_env(env: Any, held: dict[str, Reason] | None, fetches: list[str]) -> None:
    """Record the env as held, or stop where the run cannot leave it at its installed version."""
    name = env.name
    print(
        f"[{display_name(name)}] A full install would fetch {', '.join(fetches)}, whose update "
        "check failed. Run `fai-prompts update` once they are reachable.",
        file=sys.stderr,
    )
    if (
        held is None
        or setup._env_problem(env, setup._uv_tools_dir() / name) is not None
    ):
        raise ExitReason("held_source_needs_install")
    held[name] = "held_source_needs_install"


def record_install(env: Any, tools: list[dict[str, Any]]) -> None:
    """Report the installed env and write the stamps."""
    report_installed(
        setup._uv_tools_dir() / env.name / "bin" / "python",
        check_plugins=setup._OWN_PACKAGE in (env.name, *env.members),
    )
    setup.write_pyproject_stamp()
    setup.write_checkout_stamp(tools)
    telemetry_core.record_public_sources(tools)
