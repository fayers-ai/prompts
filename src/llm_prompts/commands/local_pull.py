"""Pull one local tool source."""

from __future__ import annotations

from llm_prompts.common.cli.display_name import display_name

import shlex
import subprocess
from typing import TYPE_CHECKING, NamedTuple

from llm_prompts.tools.setup import TEST_TIMEOUT

from llm_prompts.common.exit_reason import Reason, error_kind

if TYPE_CHECKING:
    from collections.abc import Collection, Sequence
    from pathlib import Path

from llm_prompts import cli


class _PullOutcome(NamedTuple):
    """The result of pulling one tool source."""

    name: str
    changed: bool
    messages: list[str]
    failed: Reason | None = None


def _source_test_warnings(name: str, repo: Path, test: str) -> list[str]:
    """Run a source's test command and describe how it went wrong, if it did."""
    from llm_prompts.git.main_sync import PRE_SYNC_REF

    try:
        if not (argv := shlex.split(test)):
            raise ValueError("empty command")
        passed = (
            subprocess.run(
                argv,
                cwd=repo,
                capture_output=True,
                check=False,
                timeout=TEST_TIMEOUT,
            ).returncode
            == 0
        )
        problem = "failed on the synced main"
    except subprocess.TimeoutExpired:
        passed, problem = False, f"timed out after {TEST_TIMEOUT}s"
    except (OSError, ValueError):
        passed, problem = False, "could not be run"
    if passed:
        return []
    return [
        f"[{display_name(name)}] warning: `{test}` {problem}; undo with: git reset --keep {PRE_SYNC_REF}"
    ]


def _pull_one_local_source(
    name: str, source: str, test: str = "", ref: str = ""
) -> _PullOutcome:
    """Pull a single local-path tool source, warning when its main then holds commits on no open PR."""
    from llm_prompts.git.main_sync import UPSTREAM, unpublished
    from llm_prompts.tools.setup import _expand

    outcome = _sync_local_source(name, source, test, ref)
    repo = _expand(source)
    if outcome.failed or not (repo / ".git").is_dir():
        return outcome
    if not (shas := unpublished(repo, UPSTREAM)):
        return outcome
    warning = (
        f"[{display_name(name)}] warning: main holds {len(shas)} commit(s) on no open PR"
        f" ({', '.join(shas)}); drop them with:"
        f" cd {shlex.quote(str(repo))} && git reset --keep {UPSTREAM}"
    )
    return outcome._replace(messages=[*outcome.messages, warning])


def _sync_local_source(
    name: str, source: str, test: str = "", ref: str = ""
) -> _PullOutcome:
    """Pull upstream changes for a single local-path tool source.

    Args:
        name: The source name, used in the messages.
        source: The configured source string.
        test: Optional command run in the source after local commits are rebased or replayed.
        ref: A remote branch, tag or commit to follow instead of the latest release tag.

    Returns:
        Whether the source moved, and message lines describing the pull outcome.
    """
    from llm_prompts.git.fetch_auth import credentials_rejected, fetch_source
    from llm_prompts.git.main_sync import (
        GIT_TIMED_OUT,
        PRE_SYNC_REF,
        UPSTREAM,
        SyncResult,
        keep_edits,
        point_upstream,
        run_git,
        sync_diverged,
        unreleased,
    )
    from llm_prompts.git.replay.rebuild import rebuild_local
    from llm_prompts.hooks.remedies import saved_conflict_notes
    from llm_prompts.tools.setup import _expand, _is_local_path

    if not _is_local_path(source):
        return _PullOutcome(name, False, [])
    repo = _expand(source)
    if not (repo / ".git").is_dir():
        return _PullOutcome(name, False, [])
    fetch, fetch_error = fetch_source(name, repo, repo in cli._FETCHED_REPOS)
    skipped = fetch.returncode != 0 and credentials_rejected(fetch)
    fetch_failed = fetch.returncode != 0 and not skipped
    unchanged = _PullOutcome(name, False, [fetch_error] if skipped else [])
    fetch_failure = _PullOutcome(
        name, False, [fetch_error], failed="source_fetch_failed"
    )
    if not point_upstream(repo, ref):
        return fetch_failure if fetch_failed else unchanged
    result = run_git(repo, "rev-list", "--count", f"HEAD..{UPSTREAM}")
    if result.returncode != 0:
        return fetch_failure if fetch_failed else unchanged
    count = int(result.stdout.strip())

    def held(synced: SyncResult, pending: Sequence[str] = ()) -> _PullOutcome:
        return _PullOutcome(
            name,
            False,
            [
                f"[{display_name(name)}] held at its version: {cli._HELD_CAUSES['source_edits_held']}",
                f"  {synced.detail}",
                *pending,
            ],
            failed="source_edits_held",
        )

    if not fetch_failed and (drops := unreleased(repo)):
        release = run_git(repo, "symbolic-ref", "--short", UPSTREAM).stdout.strip()
        synced = keep_edits(repo, lambda: rebuild_local(repo, UPSTREAM, drops))
        if synced.mode == "held":
            return held(synced)
        if synced.mode == "stopped":
            return _PullOutcome(
                name,
                False,
                [f"[{display_name(name)}] main not updated: {synced.detail}"],
            )
        if synced.mode == "failed":
            return _PullOutcome(
                name,
                False,
                [
                    f"[{display_name(name)}] could not move to release {release}",
                    f"  {synced.detail}",
                ],
                failed="source_release_failed",
            )
        moved = [
            f"[{display_name(name)}] moved to release {release}; left {len(drops)} unreleased commit(s); undo with: git reset --keep {PRE_SYNC_REF}",
            *(f"[{display_name(name)}] {note}" for note in synced.notes),
        ]
        if test:
            moved += _source_test_warnings(name, repo, test)
        return _PullOutcome(name, True, moved)
    if count == 0:
        return fetch_failure if fetch_failed else unchanged
    pull = run_git(repo, "merge", "--ff-only", "--quiet", UPSTREAM)
    if pull.returncode == 0:
        return _PullOutcome(
            name, True, [f"[{display_name(name)}] pulled {count} new commit(s)"]
        )
    pending: list[str] = []
    if pull.returncode == GIT_TIMED_OUT:
        synced = SyncResult("failed", detail=pull.stderr.strip())
    else:
        synced = sync_diverged(repo, UPSTREAM)
        pending = saved_conflict_notes(repo, name)
    if synced.mode == "held":
        return held(synced, pending)
    if synced.mode == "failed":
        return _PullOutcome(
            name,
            False,
            [
                f"[{display_name(name)}] {count} new commit(s) available but sync failed",
                f"  {synced.detail}",
                *pending,
            ],
            failed="source_merge_failed",
        )
    if synced.mode == "reset":
        message = f"[{display_name(name)}] local commits already upstream; reset to {count} new commit(s)"
    elif synced.mode == "rebased":
        message = (
            f"[{display_name(name)}] rebased local commits onto {count} new commit(s)"
        )
    elif synced.mode == "saved":
        message = f"[{display_name(name)}] moved main to {count} new commit(s)"
        if synced.replayed:
            message += f"; replayed {synced.replayed} local commit(s)"
    else:
        message = f"[{display_name(name)}] dropped squash-merged commits"
        if synced.replayed:
            message += f"; replayed {synced.replayed} local commit(s)"
        message += f"; undo with: git reset --keep {PRE_SYNC_REF}"
    messages = [message, *pending]
    if fetch_failed or skipped:
        messages.append(fetch_error)
    if test and (synced.replayed or synced.mode == "rebased"):
        messages += _source_test_warnings(name, repo, test)
    return _PullOutcome(
        name, True, messages, failed="source_fetch_failed" if fetch_failed else None
    )


def _pull_local_sources(
    failed: dict[str, Reason] | None = None,
    hold: Collection[str] = (),
    kinds: dict[str, str] | None = None,
) -> set[str]:
    """Pull upstream changes for all local-path tool sources, one thread per source.

    Args:
        failed: Collects why each tool source that could not be pulled failed, by name.
        hold: Names of tool sources to leave unpulled.
        kinds: Collects the telemetry error kind of each tool source that could not be pulled, by name.

    Returns:
        The names of the tool sources that actually moved.
    """
    from functools import partial

    from llm_prompts.tools.setup import (
        _load_config,
        _run_parallel_ordered,
        config_path,
    )

    if not config_path().exists():
        return set()

    failed = failed if failed is not None else {}
    kinds = kinds if kinds is not None else {}
    outcomes = _run_parallel_ordered(
        [
            partial(
                cli._pull_one_local_source,
                str(tool.get("name", "")),
                str(tool.get("source", "")),
                str(tool.get("test", "")),
                str(tool.get("ref", "")),
            )
            for tool in _load_config()
            if tool.get("name") not in hold
        ]
    )
    for outcome in outcomes:
        for line in outcome.messages:
            print(line)
        if outcome.failed:
            failed[outcome.name] = outcome.failed
            kinds[outcome.name] = error_kind(
                outcome.failed, "\n".join(outcome.messages)
            )
    return {outcome.name for outcome in outcomes if outcome.changed}
