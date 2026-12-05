"""Contribute commands for a PR in a GitHub repo outside the configured tools, such as the CI repo."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

from ..common.exit_reason import ExitReason
from . import api as github_api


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


def add_open_parser(subparsers: Any) -> None:
    """Add ``contribute open``, which opens a draft PR for the current branch of any repo."""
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


def require_target(
    args: argparse.Namespace, parsers: dict[str, argparse.ArgumentParser]
) -> None:
    """Fail ``contribute ready``, and ``contribute update --pr``, when neither --tool nor --repo names the repo."""
    command = getattr(args, "contribute_command", None)
    needs = command == "ready" or (command == "update" and args.numbers)
    if needs and args.tool is None and args.repo is None:
        flag = "ready" if command == "ready" else "--pr"
        parsers[args.contribute_command].error(
            f"{flag} requires --tool NAME or --repo OWNER/NAME."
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
        template = contribute.pr_template(checkout, base)
        body = contribute.pr_body(template, commits, why=why)
        report = contribute.check_pr_body(
            contribute._base_reader(checkout, base), template, body
        )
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
        why=why,
    )
    print(f"#{number}: {'already open' if existed else 'opened as a draft'}")
    return 0
