"""pushing helpers of the commit guard."""

from __future__ import annotations

from typing import TYPE_CHECKING

from llm_prompts import home
from llm_prompts.guards.git_directory import IN_PROGRESS, subcommand_at
from llm_prompts.guards.receipts import ReceiptStore, gate_label, reviewed

if TYPE_CHECKING:
    from pathlib import Path


from .worktree import _git_out

_PUSH_IN_PROGRESS = (*IN_PROGRESS, "REVERT_HEAD", "BISECT_LOG")


_PUSH_VALUE_OPTIONS = ("--repo", "-o", "--push-option", "--receive-pack", "--exec")


_PUSH_REF_OPTIONS = ("--all", "--branches", "--mirror", "--tags")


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


def _sends_commits(toplevel: Path, words: list[str]) -> bool:
    """Return whether a git push sends commits: false for `-d`/`--delete` and for refspecs that all start with a colon."""
    if any(w in ("-d", "--delete") for w in words[subcommand_at(words) + 1 :]):
        return False
    specs = _push_refspecs(toplevel, words)[1]
    by_option = any(w in _PUSH_REF_OPTIONS for w in words[subcommand_at(words) + 1 :])
    return by_option or (bool(specs) and not all(s.startswith(":") for s in specs))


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


def _quality_block(toplevel: Path) -> str | None:
    from ..quality_gate import quality_block

    return quality_block(toplevel, gate_label(toplevel))


def _unreviewed(toplevel: Path, refspecs: list[str], session: str = "") -> list[str]:
    """Return the source revision of each refspec sending a branch other than `origin/HEAD`'s whose diff against it had no clean review from a session other than ``session``.

    shortcut: an `--all` or `--mirror` push goes unchecked, upgrade when such a push skips a review.
    """
    default = _git_out(toplevel, "rev-parse", "--abbrev-ref", "origin/HEAD") or ""
    return [
        target[0]
        for spec in refspecs
        if (target := _push_target(toplevel, spec))
        and target[1] != default.partition("/")[2]
        and not reviewed(toplevel, target[0], session)
    ]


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


def _rebase_only_block(toplevel: Path, remote: str, refspec: str) -> str | None:
    """Return a message where the refspec force-pushes a branch whose patch against the remote default branch equals the one the remote branch holds, so only a rebase separates them, and the remote branch merges into the default branch cleanly, else None.

    shortcut: reads the remote from its remote-tracking refs, so a URL remote, a remote without `<remote>/HEAD` or `origin/HEAD`, a branch not fetched yet and an `--all` or `--mirror` push go unchecked.
    """
    from llm_prompts.git.conflict.base import base_conflict
    from llm_prompts.github.contribute.tips import _diff_of

    target = _push_target(toplevel, refspec)
    default = _git_out(
        toplevel, "rev-parse", "--abbrev-ref", f"{remote}/HEAD"
    ) or _git_out(toplevel, "rev-parse", "--abbrev-ref", "origin/HEAD")
    if not target or not default or target[1] == default.partition("/")[2]:
        return None
    source, branch = target
    remote_ref = f"refs/remotes/{remote}/{branch}"
    heads = [
        _git_out(toplevel, "rev-parse", "--verify", "-q", r)
        for r in (source, remote_ref)
    ]
    if not all(heads) or heads[0] == heads[1]:
        return None
    patches = []
    for head in heads:
        floor = _git_out(toplevel, "merge-base", default, head or "")
        if not floor:
            return None
        patches.append(_diff_of(toplevel, head or "", floor).patch_id)
    if (
        not patches[0]
        or patches[0] != patches[1]
        or base_conflict(toplevel, default, heads[1] or "")
    ):
        return None
    return f"MUST NOT git push {refspec}: only a rebase onto {default} separates {source} from {remote}/{branch}, which holds the same patch. A push resets the PR's approval, auto-merge and merge queue entry. Rebase only to fix a merge conflict. To update a branch that is only behind {default}, use the host's server-side branch update, such as its update-branch action. This check read HEAD from before any earlier call in the same batch ran. If a commit or rebase ran in the same batch, run the push alone in its own call."


_FOLD_PREFIXES = ("fixup!", "squash!", "amend!")


def _fold_commit_block(toplevel: Path, remote: str, refspec: str) -> str | None:
    """Return a message where the refspec sends a `fixup!`, `squash!` or `amend!` commit that the remote lacks, else None.

    shortcut: reads the remote from its remote-tracking refs, so a URL remote and an `--all` or `--mirror` push go unchecked.
    """
    target = _push_target(toplevel, refspec)
    if not target:
        return None
    subjects = _git_out(
        toplevel, "log", "--format=%s", target[0], "--not", f"--remotes={remote}"
    )
    folds = [s for s in (subjects or "").splitlines() if s.startswith(_FOLD_PREFIXES)]
    if not folds:
        return None
    return f"MUST NOT git push {refspec}: it sends `{folds[0]}`. Fold it into its commit with `git rebase --autosquash <base>`, then push with `--force-with-lease`."


def _blocked_once(store: str, toplevel: Path, command: str) -> bool:
    """Report whether to block the command in the repo: True the first time, False when it runs again right after its block."""
    retries = ReceiptStore(home.state_dir(store))
    if retries.fresh(toplevel, command):
        retries.record(toplevel, "")
        return False
    retries.record(toplevel, command)
    return True


def _push_block(repo: tuple[Path, Path], words: list[str], command: str) -> str | None:
    """Return a block message where a git push sends HEAD mid-operation, or empties a remote branch unless the command runs again right after its block, else None."""
    remote, refspecs = _push_refspecs(repo[0], words)
    if any((repo[1] / marker).exists() for marker in _PUSH_IN_PROGRESS) and any(
        spec.removeprefix("+").startswith(("HEAD", "@")) for spec in refspecs
    ):
        return "MUST finish or abort the rebase, merge, cherry-pick, revert or bisect in progress before git push of HEAD: HEAD is not the branch's real tip yet."
    missing = next(
        (
            target[0]
            for index, spec in enumerate(refspecs)
            if (target := _push_target(repo[0], spec))
            and not (spec == "tag" and index + 1 < len(refspecs))
            and _git_out(repo[0], "rev-parse", "--verify", "-q", target[0]) is None
        ),
        None,
    )
    if missing:
        return f"MUST NOT git push {missing} to {remote}: {missing} is not a ref in this repo, so the refspec cannot be pushed. Check the remote name and the ref."
    fold = next(
        (b for spec in refspecs if (b := _fold_commit_block(repo[0], remote, spec))),
        None,
    )
    if fold:
        return fold
    rebased = next(
        (b for spec in refspecs if (b := _rebase_only_block(repo[0], remote, spec))),
        None,
    )
    if rebased:
        return rebased
    emptied = next(
        (
            block
            for spec in refspecs
            if (block := _emptied_branch(repo[0], remote, spec))
        ),
        None,
    )
    return (
        emptied
        if emptied and _blocked_once("empty-push-blocks.json", repo[0], command)
        else None
    )
