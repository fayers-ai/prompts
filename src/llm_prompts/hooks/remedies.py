"""The remedies that hook blocks and notes name."""

from __future__ import annotations

from pathlib import Path

SIZE_REMEDY = (
    "\nFor a size metric, compress the file. MUST NOT split it or raise the ceiling."
    " Compression MUST keep every directive and condition, checked one by one,"
    " and MUST NOT drop a section or bullet. Edits are measured one by one,"
    " so apply size-reducing edits first, and state that order in a delegate's contract."
)

REAPPLY_INSTRUCTION = (
    "For a `reapply them with:` line, run its command. Where a conflict stops it,"
    " resolve it, run `git rebase --continue` (`--skip` for a commit upstream already"
    " holds) or `git stash drop <stash>`, then the rest of the command. Where"
    " `git stash apply --index` reports conflicts in the index, rerun it without"
    " `--index`. Where it reports that a file already exists, move that file aside,"
    " rerun it, then merge the moved file back in. Then rerun `llm-prompts update`."
    " Ask the user only where a resolution needs their judgment."
)


def saved_conflict_notes(repo: Path, name: str) -> list[str]:
    """Return each ``saved_conflicts`` line tagged with the source ``name``, then the reapply instruction when there are any."""
    from ..git.main_sync import saved_conflicts

    lines = [f"[{name}] {line}" for line in saved_conflicts(repo)]
    return [*lines, REAPPLY_INSTRUCTION] if lines else []


def reinstall_failure_note(
    *, returncode: int | None, stdout: str, stderr: str, error: Exception | None = None
) -> str:
    """Return the note for a failed auto-reinstall, naming the error or exit code and its output."""
    if isinstance(error, FileNotFoundError):
        return "Failed to auto-reinstall prompt files: llm-prompts was not found"
    if error is not None:
        return (
            "Failed to auto-reinstall prompt files:"
            " llm-prompts update timed out after 30 seconds"
        )
    output = stderr.strip() or stdout.strip()
    if stderr.strip():
        return f"Failed to auto-reinstall prompt files:\n{output}"
    note = f"Failed to auto-reinstall prompt files: llm-prompts update exited with {returncode}"
    return f"{note}:\n{output}" if output else note
