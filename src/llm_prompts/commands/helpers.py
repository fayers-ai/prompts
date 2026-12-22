"""Small helpers for the CLI commands."""

from __future__ import annotations

from llm_prompts.common.cli.display_name import display_name

import shutil
import subprocess
import sys
from typing import TYPE_CHECKING

from llm_prompts import cli
from llm_prompts.common.exit_reason import ExitReason
from llm_prompts.github import api as github_api

if TYPE_CHECKING:
    import argparse
    from collections.abc import Mapping, Sequence

    from llm_prompts.github.contribute import SyncOptions


def _sync_options(args: argparse.Namespace) -> SyncOptions:
    """Return the ``contribute sync`` options the parsed ``args`` ask for."""
    from llm_prompts.github.contribute import SyncOptions

    return SyncOptions(
        args.apply,
        args.branch,
        args.forget,
        args.ready,
        args.local,
        args.rescan,
        tuple(args.depends_on) if args.depends_on else None,
        tuple(args.no_depends_on) if args.no_depends_on else None,
        tuple(args.why) if args.why else None,
        tuple(args.title) if args.title else None,
        args.only,
        tuple(args.reviewed or ()),
    )


def _get_gh_login() -> str:
    """Return the current GitHub user's login, through gh or the GitHub API."""
    if shutil.which("gh") is None:
        try:
            return github_api.login()
        except subprocess.CalledProcessError as error:
            print(error.stderr, file=sys.stderr)
            raise ExitReason("gh_login_failed") from error
    result = subprocess.run(
        ["gh", "api", "user", "--jq", ".login"],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        print(result.stderr, file=sys.stderr)
        raise ExitReason("gh_login_failed")
    return result.stdout.strip()


def _print_held(held: Mapping[str, Sequence[str]]) -> None:
    """Print each source the update left held and the summary of what it skipped."""
    from llm_prompts.tools.auto_update import UPDATED_EXCEPT

    for name in held:
        print(
            f"[{display_name(name)}] held at its current version, so it may not match the "
            "others. Fix the errors above, then rerun `fai-prompts update`."
        )
    if held:
        print(
            UPDATED_EXCEPT
            + ", ".join(
                f"{name} ({cli._HELD_CAUSES.get(reason, reason.replace('_', ' '))})"
                for name, (reason, _) in held.items()
            )
        )


def _print_components(components: Sequence[Mapping[str, object]]) -> None:
    """Print how each component of the update ended, one line each, for the update log."""
    for part in components:
        moved = f" {part['from']} -> {part['to']}" if part["from"] != part["to"] else ""
        why = f": {part['reason']}" if part["reason"] else ""
        print(f"Component {part['name']}: {part['outcome']}{moved}{why}")
