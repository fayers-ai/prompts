"""CLI entry point for llm-prompts."""

from __future__ import annotations

import argparse
import contextlib
import shutil as shutil
import sys
from collections.abc import Sequence
from importlib.metadata import version
from pathlib import Path

from .common import telemetry
from .common.exit_reason import ExitReason
from .config.cmd.settings import run_settings_command
from .github import api as github_api  # ruff: ignore[unused-import]
from .github.any_repo import checkout_of, require_target, run_open
from .guards.commit.gate_run import run_test_receipt
from .guards.receipts import REVIEW_RECEIPTS, record_review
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
from .commands.targets import (
    _ContributeTarget as _ContributeTarget,
    _contribute_target as _contribute_target,
    _contribute_targets as _contribute_targets,
)
from .commands.local_pull import (
    _pull_one_local_source as _pull_one_local_source,
)
from .commands.local_copy import (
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
from .commands.helpers import (
    _get_gh_login as _get_gh_login,
    _sync_options,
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
    return args.command in ("install", "setup") or (
        args.command == "contribute"
        and args.contribute_command == "sync"
        and bool(args.apply)
        and not args.only
    )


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


def _check_sync_options(
    args: argparse.Namespace, sync_parser: argparse.ArgumentParser
) -> None:
    """Reject conflicting options of ``contribute sync``."""
    if args.command != "contribute" or args.contribute_command != "sync":
        return
    options = _sync_options(args)
    if options.record_edits + args.rescan > 1:
        sync_parser.error(
            "Pass only one of --branch, --forget, --ready, --local, "
            "--depends-on, --no-depends-on, --why, --title, --reviewed and --rescan."
        )
    if args.only and (options.edits_record or args.rescan):
        sync_parser.error("--only cannot be used with a record edit or --rescan.")
    if options.edits_record and args.tool is None:
        sync_parser.error(
            "--branch, --forget, --ready, --local, --depends-on, "
            "--no-depends-on, --why, --title and --reviewed require --tool NAME."
        )


def _run_issue(args: argparse.Namespace) -> int:
    """Run the ``issue`` command."""
    from .issues.cli import run_issue

    return run_issue(args)


def _run_rule_gate(args: argparse.Namespace) -> int:
    """Run the ``rule-gate`` command."""
    from .rule_gate.cli import run_rule_gate

    return run_rule_gate(args)


def _run_quality_check(args: argparse.Namespace) -> int:
    """Run the ``quality-check`` command."""
    from .guards.quality_gate import quality_block
    from .guards.receipts import gate_label

    block = quality_block(Path.cwd(), gate_label(Path.cwd()), args.base)
    if block:
        print(block)
    return int(bool(block))


def _run_session(args: argparse.Namespace) -> int:
    """Run the ``session`` command."""
    from .session.build import build

    for name, value in build(args.worktree).items():
        print(f"{name}={value}")
    return 0


def _run_watch(args: argparse.Namespace) -> int:
    """Run the ``watch`` command."""
    from .watch.core.condition import expand
    from .watch.core.registry import sources
    from .watch.core.runner import watch
    from .watch.core.source import WatchError

    if args.source == "serve":
        from .watch.core.serve import run

        return run(args.interval)
    source_type = sources()[args.source]
    try:
        expand(args.until, source_type.aliases, getattr(source_type, "values", {}))
        built = source_type.from_args(args)
        discoverer = getattr(source_type, "discoverer", None)
        discover = discoverer(args) if discoverer else None
    except WatchError as error:
        print(f"watch: {error}", file=sys.stderr)
        return 1
    return watch(
        built if isinstance(built, Sequence) else [built],
        args.until,
        interval=source_type.default_interval
        if args.interval is None
        else args.interval,
        discover=discover,
        timeout=args.timeout,
        require_all=args.all,
        follow=args.follow,
        as_json=args.json,
    )


def _run_benchmark(args: argparse.Namespace) -> int:
    """Run the ``dev`` benchmark command."""
    from .benchmark.command import RunOptions
    from .benchmark.command import run as run_benchmark

    try:
        options = RunOptions.from_args(args)
    except ValueError as error:
        args.usage_parser.error(str(error))
    return run_benchmark(options)


def _run_contribute(args: argparse.Namespace, run: telemetry.Run) -> int:
    """Run a ``contribute`` command."""
    from .github.contribute import (
        check_body,
        list_targets,
        prune_unrecorded_targets,
        run_ready,
        sync_targets,
        update_targets,
    )
    from .github.unready import run_unready

    run.subcommand = args.contribute_command
    if args.contribute_command in ("check-body", "open"):
        return (
            run_open(args.repo, args.why, args.title, args.closes)
            if args.contribute_command == "open"
            else check_body(args.body_file, Path.cwd())
        )
    with run.exit_outcome("usage_error"):
        if args.tool is not None:
            targets = [_ContributeTarget(args.tool, *_contribute_target(args.tool))]
        elif getattr(args, "repo", None):
            targets = [
                _ContributeTarget(
                    args.repo,
                    Path.cwd()
                    if args.contribute_command == "ready"
                    and not getattr(args, "wait", False)
                    else checkout_of(args.repo),
                    "",
                )
            ]
        else:
            targets = _contribute_targets(allow_empty=args.contribute_command == "list")
    if args.contribute_command == "list":
        if not targets:
            print("No local tool checkouts, so nothing to contribute.")
            return 0
        return list_targets(targets)
    if args.contribute_command == "ready":
        from .github.pr import run_pr

        return max(
            run_unready(targets[0].repo, number, args.repo)
            if args.undo
            else run_pr(*targets[0][1:], number, args.tier)
            if args.wait
            else run_ready(targets[0].repo, number, args.tier, args.repo)
            for number in args.numbers
        )
    if args.contribute_command == "prune-unrecorded":
        return prune_unrecorded_targets(targets, args.delete, args.drop or ())
    if args.contribute_command == "update":
        return update_targets(
            targets, args.apply, args.numbers or (), args.include_auto_merge
        )
    sync_options = _sync_options(args)
    linking = sync_options.depends_on or sync_options.no_depends_on
    return sync_targets(
        targets,
        "" if sync_options.edits_record else _get_gh_login(),
        sync_options,
        _contribute_targets() if linking else targets,
    )


def _run_eta(args: argparse.Namespace) -> None:
    """Run the ``eta`` subcommand."""
    if args.eta_command == "build":
        from .eta.table import write_table

        print(write_table())
    elif args.eta_command == "backtest":
        from .eta.backtest import report

        print(report(as_json=args.json))
    else:
        from .eta.report import build_report

        print(build_report())


_DEV_REPORTS = {"size-report", "context-growth", "wakeups"}


def _dev_report(args: argparse.Namespace) -> str:
    """Build the text of a ``dev`` report command.

    Returns:
        The report.
    """
    if args.dev_command == "size-report":
        from .size.report import build_report

        return str(build_report(args.base_root))
    if args.dev_command == "wakeups":
        from .size.growth.wakeups import report as wakeups_report

        return wakeups_report(args.sessions)
    from .size.growth.sources import report

    return report(args.sessions)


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
    elif args.command == "eta" and args.eta_command:
        _run_eta(args)
    elif args.command == "dev" and args.dev_command == "check":
        with run.exit_outcome("check_failed"):
            _run_size_check()
            _run_extension_factory_check()
            _run_template_lint_check()
    elif args.command == "dev" and args.dev_command in _DEV_REPORTS:
        print(_dev_report(args))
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
    parser, contribute_sub, sync_parser = build_parser(version_parser)
    args = parser.parse_args()

    require_target(args, contribute_sub.choices)

    _check_sync_options(args, sync_parser)

    if args.command == "install" and args.root:
        set_root(args.root)

    if args.command == "session-telemetry":
        telemetry.send_session(args.stats, args.spooled)
        return None

    if args.command == "review-receipt":
        return (
            record_review(Path.cwd(), REVIEW_RECEIPTS[args.receipt], args.commit)
            or None
        )

    if args.command == "test-receipt":
        return run_test_receipt(Path.cwd(), args.run) or None

    if args.command:
        run.begin(
            args.dev_command if args.command == "dev" else args.command,
            _flag_names(parser, sys.argv[1:]),
            installs=args.command in _INSTALLING_COMMANDS,
        )

    _lock_installs(args, stack)

    if _run_simple(args, run):
        return None
    runners = {
        "watch": _run_watch,
        "issue": _run_issue,
        "dev": _run_benchmark,
        "rule-gate": _run_rule_gate,
        "quality-check": _run_quality_check,
        "session": _run_session,
    }
    if args.command in runners:
        return runners[args.command](args)
    if args.command == "contribute":
        return _run_contribute(args, run)
    parser.print_help()
    sys.exit(1)
    return None


if __name__ == "__main__":
    main()
