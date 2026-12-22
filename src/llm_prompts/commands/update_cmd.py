"""Run the ``update`` command."""

from __future__ import annotations

from llm_prompts.common.cli.display_name import display_name

import json
import os
from pathlib import Path
import sys
from typing import TYPE_CHECKING

from llm_prompts.common.console import log
from llm_prompts.common.exit_reason import ExitReason, Reason, error_kind
from llm_prompts.home import old_memory_source
from llm_prompts.install import REMOVED_AGENTS, memory_binary
from llm_prompts.tools.services import serves_another_home
from llm_prompts.tools.unit.stale import refresh_memory_unit, unit_rerendered

if TYPE_CHECKING:
    import argparse

    from llm_prompts.common import telemetry

from llm_prompts import cli

from .constants import _MEMORY_TOOL, _PARTIAL_INSTALL_FAILURES, _UPDATE_RESUME_ENV
from .helpers import _print_components, _print_held
from .installed import _reexec_update, _server_code_hash


def _leave_resolve_worktree(args: argparse.Namespace) -> None:
    """Leave the resolve worktree, which the update removes, for the parent of its git common dir."""
    from llm_prompts.git.main_sync import RESOLVE_WORKTREE, _Bail, resolve_worktree

    cwd = Path.cwd()
    if RESOLVE_WORKTREE not in cwd.parts:
        return
    try:
        work = resolve_worktree(cwd)
    except _Bail:
        return
    if cwd.is_relative_to(work):
        args.only = [path.absolute() for path in args.only]
        os.chdir(work.parent.parent)


def run_update(args: argparse.Namespace, run: telemetry.Run) -> None:
    """Run the ``update`` command."""
    _leave_resolve_worktree(args)
    if args.check:
        from llm_prompts.tools.auto_update import busy_message, lock

        with lock(check=True) as free:
            if not free:
                raise ExitReason("update_running", busy_message())
            cli._check_for_updates()
        sys.exit(0)

    from llm_prompts.render.manifest import read_manifest
    from llm_prompts.tools.setup import (
        config_path,
        detect_changed_configured_tools,
        detect_stale_local_tools,
        run_setup,
    )

    resumed = os.environ.pop(_UPDATE_RESUME_ENV, None)
    move_failures = {} if resumed is not None else cli.move_old_layout()
    manifest = read_manifest()
    for name in REMOVED_AGENTS:
        if manifest.pop(name, None) is not None:
            log(
                "warn",
                f"[{display_name(name)}] no longer supported. Run `fai-prompts uninstall {name}`.",
            )
    if not manifest:
        raise ExitReason(
            "no_installed_agents",
            "No installed agents found. Run `fai-prompts install <agent>` first.",
        )

    from llm_prompts.install import (
        main as install_main,
        partial_source,
    )

    only_sources = dict.fromkeys(map(partial_source, args.only))
    if args.only and None not in only_sources:
        for only_source in only_sources:
            if failure := install_main(
                list(manifest), only=only_source, verbose=args.verbose
            ):
                run.fail_install(failure)
                sys.exit(1)
        sys.exit(cli.PARTIAL_UPDATE_EXIT if move_failures else 0)

    if resumed is None:
        from llm_prompts.size.guard import snapshot_sources

        failed_sources: dict[str, Reason] = {}
        kinds: dict[str, str] = {}
        hold = {name for name in args.hold if not name.startswith("plugin:")}
        cli._print_update_status()
        size_baseline = snapshot_sources(cli._size_guard_roots())
        changed_sources = cli._pull_local_sources(failed_sources, hold, kinds)
        hold |= set(failed_sources)

        from llm_prompts.tools.plugins import pull_plugin_sources

        failed_plugins = pull_plugin_sources(
            {n.removeprefix("plugin:") for n in args.hold if n.startswith("plugin:")}
        )
        failed_sources |= {
            f"plugin:{name}": reason for name, reason in failed_plugins.items()
        }

        def held_reasons() -> dict[str, list[str]]:
            reasons = dict.fromkeys(args.hold, "held_on_request") | failed_sources
            return {
                name: [reason, kinds.get(name) or error_kind(reason)]
                for name, reason in reasons.items()
            }

        dists_before_setup = {
            name: cli._get_installed_dist(name) for name in cli._RUN_SETUP_TRACKED_TOOLS
        }
        memory_code_before = _server_code_hash(_MEMORY_TOOL)
        standalone_before_setup = cli._standalone_tool_envs()
        stale = detect_stale_local_tools()
        changed_sources |= detect_changed_configured_tools()
        try:
            upgraded = config_path().exists() and run_setup(
                force_reinstall=stale or None, hold=hold, held=failed_sources
            )
        except BaseException:
            _print_held(held_reasons())
            raise
        held = held_reasons()
        for name in cli._RUN_SETUP_TRACKED_TOOLS:
            if cli._get_installed_dist(name) != dists_before_setup[name]:
                changed_sources.add(name)
        memory_code_after = _server_code_hash(_MEMORY_TOOL)
        if memory_code_before and memory_code_after:
            restart_memory = memory_code_before != memory_code_after
        else:
            restart_memory = _MEMORY_TOOL in changed_sources
        removed_envs = standalone_before_setup - cli._standalone_tool_envs()
        changed_sources |= removed_envs
        restart_memory |= _MEMORY_TOOL in removed_envs
        if upgraded:
            _reexec_update(
                changed_sources,
                size_baseline,
                run,
                move_failures | held,
                restart_memory,
            )
    else:
        state = json.loads(resumed)
        run.restore(state.get("telemetry"))
        held = state.get("held", {})
        changed_sources = set(state["changed_sources"])
        restart_memory = state.get("restart_memory", _MEMORY_TOOL in changed_sources)
        size_baseline = {Path(path): h for path, h in state["size_baseline"].items()}

    install_failure = install_main(
        list(manifest), size_baseline=size_baseline, verbose=args.verbose
    )

    memory_changed = _MEMORY_TOOL in changed_sources
    if binary := memory_binary():
        refresh_memory_unit(binary)
    if changed_sources:
        cli._reconfigure_agents(manifest, memory_changed=memory_changed)
    if (
        (source := old_memory_source()) or restart_memory or unit_rerendered()
    ) and not serves_another_home():
        cli._flush_memory_telemetry()
        held.update(cli._auto_migrate_memory_db(source))
        cli._restart_memory_service()

    if install_failure in _PARTIAL_INSTALL_FAILURES:
        run.fail_install(install_failure)
        held["prompts"] = [str(install_failure), str(run.error_kind)]
    elif install_failure:
        run.fail_install(install_failure)
        sys.exit(1)
    held = move_failures | held
    components = run.record_components(held, changed_sources)
    _print_components(components)
    if held:
        run.outcome = "partial"
        run.error_kind = next(iter(held.values()))[1]
        _print_held(held)
        raise ExitReason("partial_update", code=cli.PARTIAL_UPDATE_EXIT)
