"""Command line parsers for llm-prompts."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from llm_prompts.benchmark.cli.arguments import add_arguments as add_benchmark_arguments
from llm_prompts.common.cli.parser import SubcommandErrorParser
from llm_prompts.config.cmd.settings import add_settings_commands
from llm_prompts.github.any_repo import READY_EXAMPLE, add_pr_parsers, repo_parser
from llm_prompts.guards.receipts import REVIEW_RECEIPTS
from llm_prompts.install import REMOVED_AGENTS
from llm_prompts.tools import repos

from llm_prompts.rule_gate.cli import add_parser as add_rule_gate_parser

from .constants import _AGENTS
from llm_prompts.issues.parser import _add_issue_parser
from .parser_watch import _add_watch_parser


def _add_alias(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
    name: str,
    parents: list[argparse.ArgumentParser],
    **defaults: Any,
) -> None:
    """Add ``name`` as a hidden old name that parses as the command ``defaults`` name."""
    (alias := subparsers.add_parser(name, parents=parents)).set_defaults(
        usage_parser=alias, **defaults
    )


def _list_public(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
) -> None:
    """Show only the subcommands that have help text in usage and help."""
    subparsers.metavar = (
        "{" + ",".join(action.dest for action in subparsers._choices_actions) + "}"
    )


def _add_core_parsers(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
) -> None:
    """Add the install, source, setup, settings, update, uninstall and receipt commands."""
    install_parser = subparsers.add_parser(
        "install",
        help="Set up a new agent's rules, workflows, and skills. Use `update` to apply changes.",
    )
    install_parser.add_argument(
        "agent",
        choices=[*_AGENTS, "all"],
        help="Agent to install for, or 'all'.",
    )
    install_parser.add_argument(
        "-v", "--verbose", action="store_true", help="Show debug output."
    )
    install_parser.add_argument(
        "--no-update",
        action="store_true",
        help="Skip running setup before installing.",
    )
    install_parser.add_argument(
        "--agent-config",
        metavar="PATH",
        help="Kiro agent JSON to patch with resource entries.",
    )
    install_parser.add_argument(
        "--root",
        type=Path,
        metavar="DIR",
        help="Install root used as the home directory.",
    )
    source_parser = subparsers.add_parser(
        "source", help="Show source file locations for an agent."
    )
    source_parser.add_argument(
        "agent",
        choices=_AGENTS,
        help="Agent to show sources for.",
    )
    setup_parser = subparsers.add_parser(
        "setup", help="Install all configured tools with their overlay packages."
    )
    setup_parser.add_argument(
        "--init", action="store_true", help="Create a starter config file."
    )
    setup_parser.add_argument(
        "-n",
        "--dry-run",
        action="store_true",
        help="Show commands without running them.",
    )
    setup_parser.add_argument(
        "tool", nargs="?", help="Install only this tool (by name from config)."
    )
    settings_parser = subparsers.add_parser(
        "settings",
        help="Print the config file's tools, plugins and settings, its errors and the files the tools left at their old paths.",
    )
    add_settings_commands(settings_parser)
    update_parser = subparsers.add_parser(
        "update",
        help="Check for and list updates, then update all installed agents and restart services.",
    )
    update_parser.add_argument(
        "--check",
        action="store_true",
        help="Report available updates without applying them.",
    )
    update_parser.add_argument(
        "-v", "--verbose", action="store_true", help="Show every file changed."
    )
    update_parser.add_argument("--auto", action="store_true", help=argparse.SUPPRESS)
    update_parser.add_argument(
        "--hold", action="append", default=[], metavar="NAME", help=argparse.SUPPRESS
    )
    update_parser.add_argument(
        "--only",
        type=Path,
        action="append",
        default=[],
        metavar="PATH",
        help="Reinstall only the prompt or pi extension built from this edited file. "
        "Repeatable. Any file that cannot be reinstalled alone runs a full update.",
    )
    uninstall_parser = subparsers.add_parser(
        "uninstall",
        help="Remove installed rules, workflows, skills, and agent config patches.",
    )
    uninstall_parser.add_argument(
        "agent",
        choices=[*_AGENTS, *REMOVED_AGENTS, "all"],
        help="Agent to uninstall, or 'all'.",
    )
    uninstall_parser.add_argument(
        "-v", "--verbose", action="store_true", help="Show debug output."
    )
    _add_alias(subparsers, "doctor", [], command="settings", check=True)
    session_telemetry_parser = subparsers.add_parser("session-telemetry")
    session_telemetry_parser.add_argument(
        "stats",
        nargs="?",
        type=json.loads,
        help="The session's totals as JSON. Without it, only the spooled events are posted.",
    )
    session_telemetry_parser.add_argument(
        "--spooled",
        help="The uuid of the spooled event this run was started for. A dev run deletes it.",
    )
    eta_parser = subparsers.add_parser("eta")
    eta_sub = eta_parser.add_subparsers(dest="eta_command")
    eta_sub.add_parser("build", help="Write eta/table.json from the actuals file.")
    backtest = eta_sub.add_parser(
        "backtest", help="Score the old and new estimators on the actuals file."
    )
    backtest.add_argument(
        "--json", action="store_true", help="Print the metrics as JSON."
    )
    eta_sub.add_parser(
        "report",
        help="Print the estimate error per week and the median tokens and minutes per task type.",
    )
    review_receipt_parser = subparsers.add_parser("review-receipt")
    review_receipt_parser.add_argument(
        "receipt",
        choices=REVIEW_RECEIPTS,
        help="scope after --scope printed the diff, clean after the filter printed [], findings after it printed findings, declined after every finding had a reason, named where each declined finding was rare.",
    )
    review_receipt_parser.add_argument(
        "--commit",
        default="",
        help="review one commit: key the receipt by that commit's diff",
    )
    test_receipt_parser = subparsers.add_parser("test-receipt")
    test_receipt_parser.add_argument(
        "--run",
        required=True,
        metavar="COMMAND",
        help="the shell command to run here. A pass of the repo's test command on unchanged files stores its test receipt.",
    )
    quality_check_parser = subparsers.add_parser(
        "quality-check",
        help="Print the code-quality findings that block git push in the changes since --base, exiting 1 when there are any.",
    )
    quality_check_parser.add_argument(
        "--base",
        default="origin/HEAD",
        help="the ref whose merge-base with HEAD starts the checked changes",
    )


def _add_dev_parser(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
) -> None:
    """Add the ``dev`` command and the old names of its subcommands."""
    dev_parser = subparsers.add_parser(
        "dev", help="Commands for developing fai-prompts itself."
    )
    dev_sub = dev_parser.add_subparsers(dest="dev_command", required=True)
    size_report_args = argparse.ArgumentParser(add_help=False)
    size_report_args.add_argument(
        "--base-root",
        type=Path,
        required=True,
        help="Base revision's prompts directory to compare against.",
    )
    context_growth_args = argparse.ArgumentParser(add_help=False)
    context_growth_args.add_argument(
        "sessions",
        nargs="+",
        type=Path,
        help="Pi session files, or directories searched for *.jsonl files.",
    )
    benchmark_args = argparse.ArgumentParser(add_help=False)
    add_benchmark_arguments(benchmark_args)
    for name, dev_help, dev_args in (
        (
            "check",
            "Check prompt sizes against size/limits.py's thresholds and pi extensions for default factories and summary headers.",
            [],
        ),
        (
            "size-report",
            "Print a markdown report of prompt size changes against a base.",
            [size_report_args],
        ),
        (
            "context-growth",
            "Print a markdown split of pi session context by source.",
            [context_growth_args],
        ),
        (
            "wakeups",
            "Print lead turns and seconds from each CI failure to the lead's fork_resume call.",
            [context_growth_args],
        ),
        (
            "benchmark",
            "Run agents through scenarios on two fai-prompts refs and compare the results.",
            [benchmark_args],
        ),
    ):
        (
            dev_command := dev_sub.add_parser(name, help=dev_help, parents=dev_args)
        ).set_defaults(usage_parser=dev_command)
        _add_alias(subparsers, name, dev_args, command="dev", dev_command=name)


def _add_contribute_parser(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
) -> tuple[
    argparse._SubParsersAction[argparse.ArgumentParser], argparse.ArgumentParser
]:
    """Add the ``contribute`` command and return its subcommands and ``sync`` parser."""
    contribute_parser = subparsers.add_parser(
        "contribute", help="Manage derived PR branches for prompt-source commits."
    )
    contribute_sub = contribute_parser.add_subparsers(
        dest="contribute_command", required=True
    )
    tool_parser = argparse.ArgumentParser(add_help=False)
    tool_parser.add_argument(
        "--tool",
        metavar="NAME",
        help="Only contribute to this configured tool (default: every locally-cloned tool).",
    )
    contribute_sub.add_parser(
        "list",
        help="Show every derived contribution branch and its state.",
        parents=[tool_parser],
    )
    sync_parser = contribute_sub.add_parser(
        "sync",
        help="Sync recorded worktrees with main and GitHub (dry run unless --apply).",
        parents=[tool_parser],
    )
    sync_parser.add_argument(
        "--apply", action="store_true", help="Actually copy, pull, push and remove."
    )
    sync_parser.add_argument(
        "--branch", metavar="BRANCH", help="Record the worktree on this branch."
    )
    sync_parser.add_argument(
        "--forget", metavar="BRANCH", help="Stop managing this recorded branch."
    )
    sync_parser.add_argument(
        "--ready",
        metavar="BRANCH",
        help="Let sync push this branch and open its PR.",
    )
    sync_parser.add_argument(
        "--local",
        metavar="BRANCH",
        help="Stop sync pushing this branch or touching its PR.",
    )
    sync_parser.add_argument(
        "--depends-on",
        nargs=2,
        metavar=("BRANCH", "TOOL:BRANCH|OWNER/REPO#N"),
        help="Make BRANCH depend on TOOL:BRANCH in another repo, or on a PR in any repo.",
    )
    sync_parser.add_argument(
        "--no-depends-on",
        nargs=2,
        metavar=("BRANCH", "TOOL:BRANCH|OWNER/REPO#N"),
        help="Remove the dependency of BRANCH on TOOL:BRANCH or a PR.",
    )
    sync_parser.add_argument(
        "--why",
        nargs=2,
        metavar=("BRANCH", "TEXT"),
        help="Record the text sync puts under Why in BRANCH's PR.",
    )
    sync_parser.add_argument(
        "--title",
        nargs=2,
        metavar=("BRANCH", "TEXT"),
        help="Record the title sync gives BRANCH's PR instead of its first commit's subject.",
    )
    sync_parser.add_argument(
        "--rescan",
        action="store_true",
        help="Record your open PRs whose branch is checked out in a worktree.",
    )
    sync_parser.add_argument(
        "--reviewed",
        action="append",
        metavar="BRANCH",
        help="Let sync open this branch's PR ready for review, not as a draft. "
        "Pass it only once a different-model review of the diff is clean. Repeatable.",
    )
    sync_parser.add_argument(
        "--only",
        metavar="BRANCH",
        help="Sync only this recorded branch. Main copies of other branches above "
        "its replaced copy keep their content but may get new commit SHAs.",
    )

    check_body_parser = contribute_sub.add_parser(
        "check-body",
        help="Check a PR body file against the PR template, as CI does.",
    )
    check_body_parser.add_argument(
        "body_file", metavar="FILE", help="The PR body file, or - for stdin."
    )

    prune_parser = contribute_sub.add_parser(
        "prune-unrecorded",
        help="List local branches that are not recorded and are safe to delete: merged, landed or empty (dry run unless --delete).",
        parents=[tool_parser, repo_parser],
    )
    prune_parser.add_argument(
        "--delete",
        action="store_true",
        help="Delete the safe branches.",
    )
    prune_parser.add_argument(
        "--drop",
        action="append",
        metavar="BRANCH",
        help="Also delete this unrecorded branch even with unlanded work; repeatable. A branch in a clean linked worktree is saved as backup/BRANCH and its worktree removed. A recorded, open-PR, primary-checkout, dirty-worktree or ignored-files worktree branch is refused.",
    )

    update_parser = contribute_sub.add_parser(
        "update",
        help="Rebase your open PRs that are behind main, or behind the PR they build on, onto it (dry run unless --apply).",
        parents=[tool_parser, repo_parser],
    )
    update_parser.add_argument(
        "--apply",
        action="store_true",
        help="Actually run gh pr update-branch --rebase.",
    )
    update_parser.add_argument(
        "--pr",
        dest="numbers",
        action="append",
        type=int,
        metavar="NUMBER",
        help="Only update this PR; repeatable.",
    )
    update_parser.add_argument(
        "--include-auto-merge",
        action="store_true",
        help="Also update PRs with auto-merge on, which are otherwise left to the merge queue.",
    )

    ready_parser = contribute_sub.add_parser(
        "ready",
        help="Mark a PR ready with its review-tier status and review:<tier> label and enable squash auto-merge, only if its CI passes and it has no blocked* label besides blocked:dependencies.",
        parents=[tool_parser, repo_parser],
        epilog=f"Example: {READY_EXAMPLE}",
    )
    ready_parser.add_argument(
        "numbers", type=int, nargs="+", metavar="number", help="The PR numbers."
    )
    ready_parser.add_argument(
        "--wait",
        action="store_true",
        help="First check the size of the PR's prompts, review and fix it, and rebase it onto main.",
    )
    add_pr_parsers(contribute_sub, [tool_parser, repo_parser])
    ready_parser.add_argument(
        "--tier",
        help=f"The review tier. It must match one of the repo's review:<tier> labels, which it sets. What each tier needs: {repos.ci_url()}#blocked-prs.",
    )
    ready_parser.add_argument(
        "--undo",
        action="store_true",
        help="Instead take the PR out of the merge queue, turn its auto-merge off and make it a draft.",
    )
    pr_parser = subparsers.add_parser("pr", parents=[repo_parser])
    pr_parser.add_argument("numbers", type=int, nargs=1)
    pr_parser.add_argument("--tool", required=True)
    pr_parser.add_argument("--tier", required=True)
    pr_parser.set_defaults(
        command="contribute", contribute_command="ready", wait=True, undo=False
    )
    _list_public(contribute_sub)
    return contribute_sub, sync_parser


def build_parser(
    version_parser: argparse.ArgumentParser,
) -> tuple[
    argparse.ArgumentParser,
    argparse._SubParsersAction[argparse.ArgumentParser],
    argparse.ArgumentParser,
]:
    """Return the parser, the contribute subcommands and the ``contribute sync`` parser."""
    parser: argparse.ArgumentParser = SubcommandErrorParser(
        prog="fai-prompts",
        description="Manage LLM prompt rules, workflows, and skills.",
        parents=[version_parser],
    )
    subparsers = parser.add_subparsers(dest="command")
    _add_core_parsers(subparsers)
    _add_watch_parser(subparsers)
    _add_issue_parser(subparsers)
    _add_dev_parser(subparsers)
    session = subparsers.add_parser(
        "session", help="Build the agent dir of a change session."
    )
    session_sub = session.add_subparsers(dest="session_command", required=True)
    session_build = session_sub.add_parser(
        "build", help="Build the cached pi agent dir for a worktree."
    )
    session_build.add_argument("worktree", type=Path, help="Prompt repo worktree.")
    add_rule_gate_parser(subparsers)
    contribute_sub, sync_parser = _add_contribute_parser(subparsers)
    _list_public(subparsers)
    return parser, contribute_sub, sync_parser
