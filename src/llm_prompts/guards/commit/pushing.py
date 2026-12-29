"""pushing helpers of the commit guard."""

from __future__ import annotations

import fcntl
import json
import subprocess
from typing import TYPE_CHECKING

from llm_prompts import home
from llm_prompts.common.jsonfile import write_json_atomic
from llm_prompts.guards.git_directory import IN_PROGRESS, subcommand_at

if TYPE_CHECKING:
    from pathlib import Path

_PUSH_IN_PROGRESS = (*IN_PROGRESS, "REVERT_HEAD", "BISECT_LOG")


_PUSH_VALUE_OPTIONS = ("--repo", "-o", "--push-option", "--receive-pack", "--exec")


_PUSH_REF_OPTIONS = ("--all", "--branches", "--mirror", "--tags")


def _git_out(toplevel: Path, *args: str) -> str | None:
    """Return a git command's stripped output, or None where it fails."""
    result = subprocess.run(
        ["git", "-C", str(toplevel), *args], capture_output=True, text=True, check=False
    )
    return result.stdout.strip() if result.returncode == 0 else None


def _push_remote(toplevel: Path) -> str:
    """Return the remote a git push that names none sends to, as git picks it for the current branch."""
    branch = _git_out(toplevel, "symbolic-ref", "-q", "--short", "HEAD")
    keys = [
        f"branch.{branch}.pushRemote",
        "remote.pushDefault",
        f"branch.{branch}.remote",
    ]
    return next(
        (remote for key in keys if (remote := _git_out(toplevel, "config", key))),
        "origin",
    )


def _push_refspecs(toplevel: Path, words: list[str]) -> tuple[str, list[str]]:
    """Return the remote and the refspecs a git push sends, with `HEAD` for a push that names none, and none for a delete or a push of refs by option."""
    positional: list[str] = []
    by_option = False
    args = iter(words[subcommand_at(words) + 1 :])
    for word in args:
        if word in ("-d", "--delete"):
            return "", []
        by_option = by_option or word in _PUSH_REF_OPTIONS
        if word in _PUSH_VALUE_OPTIONS:
            next(args, "")
        elif not word.startswith("-"):
            positional.append(word)
    refspecs = positional[1:] or ([] if by_option else ["HEAD"])
    return (positional[0] if positional else _push_remote(toplevel)), refspecs


def _push_target(toplevel: Path, refspec: str) -> tuple[str, str] | None:
    """Return the source and the destination branch of a refspec, or None where it sends no commit to a branch."""
    source, colon, destination = refspec.removeprefix("+").partition(":")
    if not colon:
        destination = source
        if source in ("HEAD", "@"):
            destination = (
                _git_out(toplevel, "symbolic-ref", "-q", "--short", "HEAD") or ""
            )
    branch = destination.removeprefix("refs/heads/")
    tag = f"refs/tags/{source.removeprefix('refs/tags/')}"
    if (
        not source
        or not branch
        or branch.startswith("refs/")
        or _git_out(toplevel, "rev-parse", "--verify", "-q", tag)
    ):
        return None
    return source, branch


def _emptied_branch(toplevel: Path, remote: str, refspec: str) -> str | None:
    """Return a message where the refspec sends a commit with nothing beyond the remote default branch to another remote branch that holds commits beyond it, else None.

    shortcut: reads the remote from its remote-tracking refs, so a URL remote, a remote without `<remote>/HEAD` or `origin/HEAD`, a branch not fetched yet and an `--all` or `--mirror` push go unchecked, upgrade when such a push empties a PR branch.
    """
    target = _push_target(toplevel, refspec)
    default = _git_out(
        toplevel, "rev-parse", "--abbrev-ref", f"{remote}/HEAD"
    ) or _git_out(toplevel, "rev-parse", "--abbrev-ref", "origin/HEAD")
    if not target or not default or target[1] == default.partition("/")[2]:
        return None
    source, branch = target
    lost = _git_out(
        toplevel,
        "rev-list",
        "--count",
        f"refs/remotes/{remote}/{branch}",
        "--not",
        default,
    )
    ahead = _git_out(toplevel, "rev-list", "--count", source, "--not", default)
    if lost in (None, "0") or ahead != "0":
        return None
    return f"MUST NOT git push {refspec}: {source} holds no commits beyond {default}, so the push would drop {remote}/{branch}'s commits and close its PR. If this reset is intentional, run the exact same command again to proceed."


def _blocked_once(toplevel: Path, command: str) -> bool:
    """Report whether to block the command in the repo: True the first time, False when it runs again right after its block."""
    path = home.state_dir("empty-push-blocks.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_name(f"{path.name}.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            blocked = json.loads(path.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            blocked = {}
        again = blocked.pop(str(toplevel), None) == command
        if not again:
            blocked[str(toplevel)] = command
        write_json_atomic(path, blocked)
    return not again


def _push_block(repo: tuple[Path, Path], words: list[str], command: str) -> str | None:
    """Return a block message where a git push sends HEAD mid-operation, or empties a remote branch unless the command runs again right after its block, else None."""
    remote, refspecs = _push_refspecs(repo[0], words)
    if any((repo[1] / marker).exists() for marker in _PUSH_IN_PROGRESS) and any(
        spec.removeprefix("+").startswith(("HEAD", "@")) for spec in refspecs
    ):
        return "MUST finish or abort the rebase, merge, cherry-pick, revert or bisect in progress before git push of HEAD: HEAD is not the branch's real tip yet."
    emptied = next(
        (
            block
            for spec in refspecs
            if (block := _emptied_branch(repo[0], remote, spec))
        ),
        None,
    )
    return emptied if emptied and _blocked_once(repo[0], command) else None
