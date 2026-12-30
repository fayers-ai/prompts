"""CLI entry point for llm-prompts."""

from __future__ import annotations

import argparse
import contextlib
import shutil as shutil
import sys
from importlib.metadata import version

from .common import telemetry
from .common.exit_reason import ExitReason
from .config.cmd.settings import run_settings_command
from .home import move_old_layout as move_old_layout
from .home import set_root
from .install import prompts_dir as prompts_dir
from .tools.services import restart_memory_service as restart_memory_service
from .commands.constants import (
    PARTIAL_UPDATE_EXIT as PARTIAL_UPDATE_EXIT,
    _ARGPARSE_USAGE_ERROR as _ARGPARSE_USAGE_ERROR,
    _FETCHED_REPOS as _FETCHED_REPOS,
    _HELD_CAUSES as _HELD_CAUSES,
    _INSTALLING_COMMANDS,
    _RUN_SETUP_TRACKED_TOOLS as _RUN_SETUP_TRACKED_TOOLS,
)
from .commands.sources import (
    _collect_sources as _collect_sources,
    _get_root_dir as _get_root_dir,
    _print_parked_state as _print_parked_state,
    _print_sources,
    _run_extension_factory_check as _run_extension_factory_check,
    _run_template_lint_check as _run_template_lint_check,
    _run_size_check as _run_size_check,
    _size_guard_roots as _size_guard_roots,
)
from .commands.installed import (
    _get_installed_commit as _get_installed_commit,
    _get_installed_dist as _get_installed_dist,
    _get_installed_version as _get_installed_version,
)
from .commands.update_messages import (
    UpdateCheckFailure as UpdateCheckFailure,
    _fingerprint_versions as _fingerprint_versions,
    _local_source_messages as _local_source_messages,
    _remote_source_messages as _remote_source_messages,
    _source_identity as _source_identity,
    _waiting_conflict_messages as _waiting_conflict_messages,
)
from .commands.local_pull import (
    _pull_one_local_source as _pull_one_local_source,
    _pull_local_sources as _pull_local_sources,
)
from .commands.update_flow import (
    _auto_migrate_memory_db as _auto_migrate_memory_db,
    _check_for_updates as _check_for_updates,
    _collect_update_messages as _collect_update_messages,
    _flush_memory_telemetry as _flush_memory_telemetry,
    _installed_fingerprint as _installed_fingerprint,
    _print_update_status as _print_update_status,
    _reconfigure_agents as _reconfigure_agents,
    _standalone_tool_envs as _standalone_tool_envs,
    _update_sources as _update_sources,
)
from .commands.parser import (
    build_parser,
)
from .commands.install_cmd import (
    run_install,
)
from .commands.setup_cmd import (
    run_setup_command,
)
from .commands.update_cmd import (
    run_update,
)

_restart_memory_service = restart_memory_service


def main() -> int | None:
    """Run the llm-prompts CLI, reporting anonymous telemetry when it finishes."""
    with telemetry.Run(_get_installed_version) as run, contextlib.ExitStack() as stack:
        return _run_command(run, stack)


def main_deprecated() -> int | None:
    """Run the CLI under its old ``llm-prompts`` name, warning that ``fai-prompts`` replaces it."""
    print(
        "warning: llm-prompts is deprecated. Use fai-prompts instead.",
        file=sys.stderr,
    )
    return main()


def _changes_installed_versions(args: argparse.Namespace) -> bool:
    """Whether the command moves installed versions, and so must not run alongside another that does."""
    if args.command == "update":
        return not args.check
    return args.command in ("install", "setup")


def _flag_names(parser: argparse.ArgumentParser, argv: list[str]) -> list[str]:
    """Return the sorted known option names present in argv, without their values."""
    known: set[str] = set()
    pending = [parser]
    while pending:
        for action in pending.pop()._actions:
            known.update(action.option_strings)
            if isinstance(action, argparse._SubParsersAction):
                pending.extend(action.choices.values())
    return sorted({t for a in argv if (t := a.split("=", 1)[0]) in known})


def _run_benchmark(args: argparse.Namespace) -> int:
    """Run the ``dev`` benchmark command."""
    from .benchmark.command import RunOptions
    from .benchmark.command import run as run_benchmark

    try:
        options = RunOptions.from_args(args)
    except ValueError as error:
        args.usage_parser.error(str(error))
    return run_benchmark(options)


def _run_simple(args: argparse.Namespace, run: telemetry.Run) -> bool:
    """Run a command that has no exit code of its own, and return whether ``args`` named one."""
    if args.command == "install":
        run_install(args, run)
    elif args.command == "source":
        _print_sources(args.agent)
    elif args.command == "setup":
        run_setup_command(args)
    elif args.command == "update":
        run_update(args, run)
    elif args.command == "settings":
        run_settings_command(args)
    elif args.command == "uninstall":
        from .install import uninstall

        uninstall(None if args.agent == "all" else [args.agent], verbose=args.verbose)
    elif args.command == "dev" and args.dev_command == "check":
        with run.exit_outcome("check_failed"):
            _run_size_check()
            _run_extension_factory_check()
            _run_template_lint_check()
    elif args.command == "dev" and args.dev_command == "size-report":
        from .size.report import build_report

        print(build_report(args.base_root))
    else:
        return False
    return True


def _lock_installs(
    args: argparse.Namespace, stack: contextlib.ExitStack[bool | None]
) -> None:
    """Take the update lock, held for the run where the command changes installed versions.

    Any other command waits for a running update to finish, so it does not import
    modules the update is reinstalling. ``update --check`` takes its own lock and never waits.
    """
    if args.command == "update" and args.check:
        return
    from .tools.auto_update import (
        busy_message,
        lock,
        lock_wait,
    )

    with contextlib.ExitStack() as wait_stack:
        if not wait_stack.enter_context(lock(wait=lock_wait())):
            raise ExitReason("update_running", busy_message())
        if _changes_installed_versions(args):
            stack.enter_context(wait_stack.pop_all())


def _run_command(
    run: telemetry.Run, stack: contextlib.ExitStack[bool | None]
) -> int | None:
    """Parse the command line and run the chosen command."""
    version_parser = argparse.ArgumentParser(add_help=False)
    version_parser.add_argument(
        "--version", action="store_true", help="Print the installed version and exit."
    )
    if version_parser.parse_known_args()[0].version:
        print(f"fai-prompts {version('llm-prompts')}")
        return 0
    parser = build_parser(version_parser)
    args = parser.parse_args()

    if args.command == "install" and args.root:
        set_root(args.root)

    if args.command:
        run.begin(
            args.dev_command if args.command == "dev" else args.command,
            _flag_names(parser, sys.argv[1:]),
            installs=args.command in _INSTALLING_COMMANDS,
        )

    _lock_installs(args, stack)

    if _run_simple(args, run):
        return None
    if args.command == "dev":
        return _run_benchmark(args)
    parser.print_help()
    sys.exit(1)
    return None


if __name__ == "__main__":
    main()
