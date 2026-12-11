"""worktree helpers of the commit guard."""

from __future__ import annotations

from functools import partial
import hashlib
import json
import os
import subprocess
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path


_MARKS_CHARS = 64_000


def _git_diff(toplevel: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
    """Run `git diff` between the index and working tree of the repo, without external diff or text conversion."""
    return subprocess.run(
        ["git", "-C", str(toplevel), "diff", "--no-ext-diff", "--no-textconv", *args],
        capture_output=True,
        check=False,
        env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"},
    )


def _unstaged(toplevel: Path) -> dict[str, str]:
    """Return a hash of the working tree content and mode of each tracked file whose content or mode differs from the index."""
    # shortcut: hashes every unstaged file twice (git blob and sha256) on each marked shell call, so large unstaged binaries slow each call; hash by stat (size, mtime) once that cost shows up.
    git = ["git", "-C", str(toplevel)]
    run = partial(subprocess.run, capture_output=True, check=False)
    fields = os.fsdecode(run([*git, "diff-files", "-z"]).stdout).split("\0")
    entries = {
        name: meta[1:].split(" ")
        for meta, name in zip(fields[::2], fields[1::2], strict=False)
    }
    present = [
        (name, blob)
        for name, (old_mode, new_mode, blob, *_) in entries.items()
        if old_mode == new_mode
        and new_mode in ("100644", "100755")
        and not {"\n", "\r"} & set(name)
        and not name.startswith('"')
        and (toplevel / name).is_file()
    ]
    touched: set[str] = set()
    if present:
        hashed = run(
            [*git, "hash-object", "--stdin-paths"],
            input=os.fsencode("\n".join(name for name, _ in present)),
        )
        worktree = os.fsdecode(hashed.stdout).split()
        if hashed.returncode == 0 and len(worktree) == len(present):
            touched = {
                name
                for (name, blob), new in zip(present, worktree, strict=True)
                if blob == new
            }
    return {
        name: hashlib.sha256(
            b"file\0" + new_mode.encode() + b"\0" + path.read_bytes()
            if path.is_file()
            else b"none"
        ).hexdigest()
        for name, (_, new_mode, *_) in entries.items()
        if name not in touched and (path := toplevel / name)
    }


def _add_mark(key: str, snapshot: dict[str, str], old: str | None) -> str:
    """Return the stored start snapshots with the snapshot under the key as the latest, dropping the oldest ones past the size budget."""
    marks = {k: v for k, v in json.loads(old or "{}").items() if k != key} | {
        key: snapshot
    }
    while len(marks) > 1 and len(json.dumps(marks)) > _MARKS_CHARS:
        del marks[next(iter(marks))]
    return json.dumps(marks)


def _drop_mark(key: str, old: str | None) -> str:
    """Return the stored start snapshots without the one under the key."""
    return json.dumps({k: v for k, v in json.loads(old or "{}").items() if k != key})


def _change_paths(added: set[str], removed: set[str], old: str | None) -> str:
    """Return the stored paths with the added ones and without the removed ones."""
    return json.dumps(sorted({*json.loads(old or "[]"), *added} - removed))


def _dirty(toplevel: Path) -> bool:
    """Report whether the repo has uncommitted or untracked changes."""
    status = subprocess.run(
        ["git", "-C", str(toplevel), "status", "--porcelain"],
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"},
    )
    return bool(status.stdout.strip())


def _git_out(toplevel: Path, *args: str) -> str | None:
    """Return a git command's stripped output, or None where it fails."""
    result = subprocess.run(
        ["git", "-C", str(toplevel), *args], capture_output=True, text=True, check=False
    )
    return result.stdout.strip() if result.returncode == 0 else None
