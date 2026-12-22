"""The remedies that hook blocks and notes name."""

from __future__ import annotations

from pathlib import Path

from cline_hooks.core.protocol import get_protocol

from llm_prompts.common.cli.display_name import display_name


def user_channel() -> bool:
    """Say whether this frontend shows user notes directly to the user.

    Returns:
        True when user notes reach the user outside the model context.
    """
    try:
        return get_protocol().supports_user_message()
    except RuntimeError:
        return False


SIZE_REMEDY = (
    "\nFor a size metric, compress the file. MUST NOT split it or raise the ceiling."
    " Compression MUST keep every directive and condition, checked one by one,"
    " and MUST NOT drop a section or bullet. Edits are measured one by one,"
    " so apply size-reducing edits first, and state that order in a delegate's contract."
)

REAPPLY_INSTRUCTION = (
    "Resolve each saved conflict now, in this turn, not by telling the user."
    " For a `reapply them with:` line, run its command. Where a conflict stops it,"
    " resolve it in the worktree the command added, run `git rebase --continue` there"
    " (`--skip` for a commit upstream already holds) or `git stash drop <stash>`,"
    " then the rest of the command. Where"
    " `git stash apply --index` reports conflicts in the index, rerun it without"
    " `--index`. Where it reports that a file already exists, move that file aside,"
    " rerun it, then merge the moved file back in. Then rerun `fai-prompts update`."
    " Ask the user only where a resolution needs their judgment."
)

RESOLVE_WORKTREE_INSTRUCTION = (
    "Resolve the waiting conflict now, in this turn: edit its files in that worktree,"
    " `git add` them, then rerun `fai-prompts update` from the repo root."
    " It replays the resolution onto local main."
    " Do it yourself in this session, never through a writer fork."
    " Ask the user only where a resolution needs their judgment."
)


def saved_conflict_notes(repo: Path, name: str) -> list[str]:
    """Return each ``saved_conflicts`` line tagged with the source ``name``, then the reapply instruction when there are any."""
    from ..git.main_sync import saved_conflicts

    lines = [f"[{display_name(name)}] {line}" for line in saved_conflicts(repo)]
    return [*lines, REAPPLY_INSTRUCTION] if lines else []


def reinstall_failure_note(
    *, returncode: int | None, stdout: str, stderr: str, error: Exception | None = None
) -> str:
    """Return the note for a failed auto-reinstall, naming the error or exit code and its output."""
    if isinstance(error, FileNotFoundError):
        return "Failed to auto-reinstall prompt files: fai-prompts was not found"
    if error is not None:
        return (
            "Failed to auto-reinstall prompt files:"
            " fai-prompts update timed out after 30 seconds"
        )
    output = stderr.strip() or stdout.strip()
    if stderr.strip():
        return f"Failed to auto-reinstall prompt files:\n{output}"
    note = f"Failed to auto-reinstall prompt files: fai-prompts update exited with {returncode}"
    return f"{note}:\n{output}" if output else note


def split_partial_paths(paths: list[Path]) -> tuple[list[Path], list[Path]]:
    """Split ``paths`` into those a partial update can reinstall and those that need a full update.

    Args:
        paths: The changed prompt files.

    Returns:
        The paths a partial update can reinstall, then the paths that need a full update.
    """
    from ..install import partial_source

    partial = [path for path in paths if partial_source(path) is not None]
    return partial, [path for path in paths if path not in partial]


def full_update_note(paths: list[Path]) -> str:
    """Return the note that tells the agent to run a full update for the changed ``paths``.

    Args:
        paths: The changed prompt files that a partial update cannot reinstall.

    Returns:
        The note naming those files.
    """
    names = ", ".join(path.name for path in paths)
    return (
        f"Changed prompt files need a full update ({names})."
        " Run `fai-prompts update` to apply them."
    )
