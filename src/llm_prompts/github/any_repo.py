"""Contribute commands for a PR in a GitHub repo outside the configured tools, such as the CI repo."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..common.exit_reason import ExitReason
from . import api as github_api

if TYPE_CHECKING:
    from .contribute import BodyReport


def repo_slug(value: str) -> str:
    """Return ``value`` when it reads OWNER/NAME, else fail the argument."""
    owner, _, name = value.partition("/")
    if not owner or not name or "/" in name:
        raise argparse.ArgumentTypeError(f"{value!r} is not OWNER/NAME")
    return value


repo_parser = argparse.ArgumentParser(add_help=False)
repo_parser.add_argument(
    "--repo",
    type=repo_slug,
    metavar="OWNER/NAME",
    help="A GitHub repo outside the configured tools, such as the CI repo. "
    "Commands that need a checkout use the current directory.",
)


def add_pr_parsers(subparsers: Any, parents: list[argparse.ArgumentParser]) -> None:
    """Add ``contribute open`` and the hidden ``unready``.

    ``open`` opens a draft PR for the current branch of any repo. ``unready`` is the
    old name of ``contribute ready --undo``.
    """
    parser = subparsers.add_parser(
        "open",
        help="Push the current branch of the repo checked out here and open its draft PR "
        "from the repo's template. Needs a clean pr-review of the branch.",
    )
    parser.add_argument("--repo", type=repo_slug, required=True, metavar="OWNER/NAME")
    parser.add_argument("--why", required=True, help="The text under the PR's Why.")
    parser.add_argument(
        "--title", help="The PR title (default: the first commit's subject)."
    )
    unready = subparsers.add_parser("unready", parents=parents)
    unready.add_argument("numbers", type=int, nargs="+")
    unready.set_defaults(contribute_command="ready", undo=True, wait=False, tier=None)


def require_target(
    args: argparse.Namespace, parsers: dict[str, argparse.ArgumentParser]
) -> None:
    """Fail ``contribute ready`` and ``update --pr`` without exactly one of --tool and --repo.

    Also fail ``contribute ready`` without --tier or --undo, or with both --undo and --wait.
    """
    command = getattr(args, "contribute_command", None)
    if command == "ready" and not (args.tier or args.undo):
        parsers[command].error("ready needs --tier, or --undo.")
    if command == "ready" and args.undo and args.wait:
        parsers[command].error("--wait and --undo cannot be combined.")
    needs = command == "ready" or (command == "update" and args.numbers)
    flag = "--pr" if command == "update" else command
    if needs and args.tool is None and args.repo is None:
        parsers[args.contribute_command].error(
            f"{flag} requires --tool NAME or --repo OWNER/NAME."
        )
    if needs and args.tool is not None and args.repo is not None:
        parsers[args.contribute_command].error(
            f"{flag} takes --tool NAME or --repo OWNER/NAME, not both."
        )


def checkout_of(slug: str) -> Path:
    """Return the current directory when it is a checkout of ``slug``."""
    checkout = Path.cwd()
    found = "/".join(github_api.base_repo(checkout))
    if found.lower() != slug.lower():
        raise ExitReason(
            "no_github_remote", f"{checkout} is a checkout of {found}, not {slug}."
        )
    return checkout


_OPTIONAL_SECTIONS = ("Dependencies", "Issues")


def _template(checkout: Path, base: str) -> str:
    """Return the PR template on ``base``, or empty when it has none."""
    from . import contribute

    try:
        return contribute.pr_template(checkout, base)
    except contribute.PrBodyCheckError:
        return ""


def body_report(checkout: Path, base: str, template: str, body: str) -> BodyReport:
    """Check ``body`` with the PR body checker on ``base``, else against every non-optional ``template`` section."""
    from . import contribute

    read = contribute._base_reader(checkout, base)
    try:
        read(contribute._PR_LIMITS_PATH)
        read(contribute._PR_CHECKER_PATH)
    except contribute.PrBodyCheckError:
        filled = contribute._sections(body)
        return contribute.BodyReport(
            [
                heading
                for heading in contribute._sections(template)
                if heading not in _OPTIONAL_SECTIONS and not filled.get(heading)
            ],
            "<!--" in body,
        )
    return contribute.check_pr_body(read, template, body)


def run_open(slug: str, why: str, title: str | None) -> int:
    """Push the current branch of the ``slug`` checkout here and open its draft PR, unless a gate blocks it."""
    from . import contribute

    checkout = checkout_of(slug)
    branch = contribute._git("branch", "--show-current", repo=checkout)
    base = contribute.base_ref(checkout)
    remote, default = base.split("/", 1)
    if branch in ("", default):
        print(f"open: check out a branch other than {default}.", file=sys.stderr)
        return 1
    contribute.fetch_base(checkout, remote)
    log = contribute._git(
        "log", "--reverse", "--format=%H%x09%s", f"{base}..HEAD", repo=checkout
    )
    commits = [
        contribute.Commit(sha, subject, ())
        for sha, _, subject in (line.partition("\t") for line in log.splitlines())
    ]
    if not commits:
        print(f"open: {branch} has no commits over {base}.", file=sys.stderr)
        return 1
    try:
        template = _template(checkout, base)
        body = contribute.pr_body(template, commits, why=why)
        report = body_report(checkout, base, template, body)
    except contribute.PrBodyCheckError as error:
        print(f"open: {error}", file=sys.stderr)
        return 1
    blocks = [
        *report.problems,
        contribute._review_block(checkout, branch),
        contribute._review_limit_block(checkout, branch),
    ]
    if any(blocks):
        print(
            *(f"open: {block}" for block in blocks if block), sep="\n", file=sys.stderr
        )
        return 1
    contribute._git_network(
        "push", "--set-upstream", "origin", f"HEAD:{branch}", repo=checkout
    )
    number, existed = contribute._open_pr(
        checkout,
        base,
        branch,
        "",
        title or contribute.pr_title(commits),
        commits,
        body=body,
    )
    print(f"#{number}: {'already open' if existed else 'opened as a draft'}")
    return 0
