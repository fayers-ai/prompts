"""The ``issue`` command parser."""

from __future__ import annotations

from typing import TYPE_CHECKING

from llm_prompts.github.any_repo import repo_slug
from llm_prompts.issues.score import EFFORT_FLAG_NAMES, FLAG_NAMES
from llm_prompts.tools.repos import normalize_repo

if TYPE_CHECKING:
    import argparse


def _fai_slug(value: str) -> str:
    """Return ``value`` as OWNER/NAME, accepting a URL or host form."""
    return repo_slug(normalize_repo(value))


def _add_flag_arguments(parser: argparse.ArgumentParser, required: bool) -> None:
    group = parser.add_mutually_exclusive_group(required=required)
    group.add_argument(
        "--flag",
        action="append",
        choices=FLAG_NAMES,
        help="A priority flag. Repeat for several.",
    )
    group.add_argument(
        "--no-flags", action="store_true", help="The issue has no priority flag."
    )
    parser.add_argument(
        "--times-seen",
        type=int,
        help="Raise Times seen to this number. A lower number changes nothing.",
    )


def _add_effort_arguments(parser: argparse.ArgumentParser, required: bool) -> None:
    group = parser.add_mutually_exclusive_group(required=required)
    group.add_argument(
        "--effort-flag",
        action="append",
        choices=EFFORT_FLAG_NAMES,
        help="An effort flag. Repeat for several.",
    )
    group.add_argument(
        "--no-effort-flags", action="store_true", help="The issue has no effort flag."
    )
    parser.add_argument(
        "--lines",
        type=int,
        help="Est lines: the expected changed lines over all PRs."
        ' Required unless the effort flag "Open design" is set.',
    )


def _add_issue_parser(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
) -> None:
    """Add the ``issue`` command with its ``create`` and ``score`` subcommands."""
    issue_parser = subparsers.add_parser(
        "issue", help="File and rank issues by the priority score."
    )
    issue_sub = issue_parser.add_subparsers(dest="issue_command", required=True)

    create = issue_sub.add_parser(
        "create", help="Create an issue with its priority and effort inputs."
    )
    create.add_argument("-R", "--repo", type=_fai_slug, required=True)
    create.add_argument("--title", required=True)
    create.add_argument(
        "--body-file", required=True, help="The issue body file, or - for stdin."
    )
    create.add_argument("--type", help="The issue type, such as Bug.")
    create.add_argument("--label", action="append", default=[])
    _add_flag_arguments(create, required=False)
    _add_effort_arguments(create, required=False)
    create.add_argument(
        "--run-taggers",
        action="store_true",
        help="Run the taggers in a minimal-context subprocess on the cheap model.",
    )
    create.add_argument(
        "--override-reason",
        help="Why flags you give replace the --run-taggers output. Required with them.",
    )
    create.add_argument(
        "--checked-duplicates",
        action="store_true",
        help="Confirm you checked the possible duplicates that were listed.",
    )
    create.add_argument(
        "--parent", type=int, help="The number of the parent issue to link."
    )

    discover = issue_sub.add_parser(
        "discover", help="List the open PRs of the user in the own repos."
    )
    discover.add_argument("--json", action="store_true", required=True)

    rescore = issue_sub.add_parser(
        "score", help="Score an issue, or every open issue of some repos."
    )
    rescore.add_argument(
        "-R",
        "--repo",
        type=repo_slug,
        action="append",
        help="The repo of the issue. Repeat for several with --write."
        " Defaults to the current checkout.",
    )
    rescore.add_argument(
        "number",
        type=int,
        nargs="?",
        help="Required unless --write is given. With --write, scores only this issue"
        " and, with --dates, shifts only the dates that change.",
    )
    rescore.add_argument(
        "--write",
        action="store_true",
        help="Score every open issue a person filed, or only issue N,"
        " and write the results.",
    )
    rescore.add_argument(
        "--dates",
        action="store_true",
        help="With --write, also write Start date, Target date and Days taken.",
    )
    rescore.add_argument(
        "--dates-only",
        action="store_true",
        help="With --write, score nothing: plan and write only Start date, Target"
        " date and Days taken from the stored scores. Takes no issue number.",
    )
    _add_flag_arguments(rescore, required=False)
    _add_effort_arguments(rescore, required=False)

    preview = issue_sub.add_parser(
        "preview",
        help="Show what the issue-scoring workflow would compute. Writes nothing.",
    )
    preview.add_argument(
        "-R",
        "--repo",
        type=repo_slug,
        action="append",
        help="A repo to rank. Repeat for several. Defaults to the current checkout.",
    )

    priority = issue_sub.add_parser(
        "priority",
        help="Print the stored Priority score of issues as JSON. Writes nothing.",
    )
    priority.add_argument("refs", nargs="+", metavar="OWNER/REPO#N")

    report = issue_sub.add_parser(
        "report", help="Send an anonymous sighting of a problem in a tool repo."
    )
    report.add_argument("-R", "--repo", type=repo_slug, required=True)
    report.add_argument("--component", required=True, help="Where the problem is.")
    report.add_argument(
        "--flag",
        action="append",
        choices=FLAG_NAMES,
        required=True,
        help="A priority flag. Repeat for several.",
    )
