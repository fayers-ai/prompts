"""The record of worktree branches that ``contribute`` manages."""

from __future__ import annotations

import fcntl
import json
import os
import shutil
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, NamedTuple

from .. import home
from ..common.jsonfile import write_json_atomic


def _git() -> str:
    """Return the git on the current PATH, read per call."""
    return shutil.which("git") or "git"


RECORD_ENV = "LLM_PROMPTS_CONTRIBUTE_RECORD"
_LOCK_POLL_SECONDS = 1


class CorruptRecord(Exception):
    """The record could not be read and was set aside."""


class Link(NamedTuple):
    """A worktree branch another one depends on; ``ref`` is ``owner/repo#N`` once that branch has a PR."""

    repo: str
    branch: str
    ref: str = ""
    extra: tuple[tuple[str, Any], ...] = ()


class WorktreeEntry(NamedTuple):
    """One worktree branch that is one PR, with the state last seen for it.

    ``dropped_refs`` are refs of removed links whose Depends on line sync wrote
    and has not yet taken out of the PR body.
    ``copied`` is the author time and subject of the first commit when sync last
    copied the branch into local main, and ``copied_tip`` is the branch tip it copied.
    ``why`` is the text sync puts under Why when it opens the PR.
    ``title`` is the PR title sync gives the PR instead of the one it makes from the commits.
    ``synced_title`` is the PR title sync last wrote, so a title edited since is kept.
    ``reviewed`` makes sync open the PR ready for review, not as a draft.
    ``extra`` holds the record keys this version does not know, kept so a save
    writes them back.
    """

    repo: str
    branch: str
    path: str
    pr: int | None
    pr_state: str | None
    remote_head: str | None
    ready: bool = False
    depends_on: tuple[Link, ...] = ()
    dropped_refs: tuple[str, ...] = ()
    copied: str | None = None
    copied_tip: str | None = None
    why: str = ""
    title: str = ""
    synced_title: str = ""
    reviewed: bool = False
    extra: tuple[tuple[str, Any], ...] = ()


RECORD_HINT = (
    ". Record it with: fai-prompts contribute sync --rescan, or --branch BRANCH"
)
"""What a "not recorded" error adds to say how to record the branch."""


def record_path() -> Path:
    """Return the record file, overridable through ``RECORD_ENV``."""
    override = os.environ.get(RECORD_ENV)
    return Path(override) if override else home.data_dir("contribute-worktrees.json")


def _fields_from_json(fields: tuple[str, ...], data: dict[str, Any]) -> dict[str, Any]:
    """Split ``data`` into the known ``fields`` and the ``extra`` keys."""
    known = set(fields) - {"extra"}
    return {
        **{key: data[key] for key in data if key in known},
        "extra": tuple((k, v) for k, v in data.items() if k not in known),
    }


def _as_json(record: Link | WorktreeEntry) -> dict[str, Any]:
    return {
        **dict(record.extra),
        **{k: v for k, v in record._asdict().items() if k != "extra"},
    }


def _entry_from_json(data: dict[str, Any]) -> WorktreeEntry:
    return WorktreeEntry(
        **{
            **_fields_from_json(WorktreeEntry._fields, data),
            "depends_on": tuple(
                Link(**_fields_from_json(Link._fields, link))
                for link in data.get("depends_on", ())
            ),
            "dropped_refs": tuple(data.get("dropped_refs", ())),
        }
    )


def _corrupt_copy_name(path: Path) -> Path:
    return path.with_name(f"{path.name}.corrupt-{time.strftime('%Y%m%dT%H%M%S')}")


def load_entries(path: Path) -> list[WorktreeEntry]:
    """Read the recorded entries; a missing record holds none.

    An entry that cannot be read is skipped with a warning, and the record is
    copied to ``.corrupt-<time>`` first.

    Raises:
        CorruptRecord: The record was unreadable and has been renamed aside.
    """
    if not path.exists():
        return []
    try:
        records = json.loads(path.read_text(encoding="utf-8"))["entries"]
        if not isinstance(records, list):
            raise TypeError("entries is not a list")
    except (OSError, ValueError, TypeError, KeyError) as error:
        aside = _corrupt_copy_name(path)
        path.replace(aside)
        raise CorruptRecord(
            f"{path} is unreadable and was renamed to {aside.name}; "
            "rebuild it with: fai-prompts contribute sync --rescan"
        ) from error
    entries: list[WorktreeEntry] = []
    skipped: list[str] = []
    for index, record in enumerate(records):
        try:
            entries.append(_entry_from_json(record))
        except (AttributeError, TypeError):
            skipped.append(f"entry {index}: {record!r}")
    if skipped:
        copy = _corrupt_copy_name(path)
        shutil.copy2(path, copy)
        print(
            f"{path}: skipped unreadable {'; '.join(skipped)} (record copied to {copy.name})",
            file=sys.stderr,
        )
    return entries


def copied_identities(repo: Path) -> set[str]:
    """Return the ``copied`` identity of each recorded entry of ``repo``, or none when the record is unreadable."""
    try:
        entries = load_entries(record_path())
    except CorruptRecord:
        return set()
    return {
        e.copied
        for e in entries
        if e.copied and e.repo == str(repo.expanduser().resolve())
    }


def save_entries(path: Path, entries: list[WorktreeEntry]) -> None:
    """Write ``entries`` to the record."""
    write_json_atomic(
        path,
        {
            "entries": [
                {
                    **_as_json(entry),
                    "depends_on": [_as_json(link) for link in entry.depends_on],
                }
                for entry in entries
            ]
        },
    )


class LockHeld(Exception):
    """Another contribute run holds the record lock."""


@contextmanager
def locked(path: Path, wait: float = 0) -> Iterator[None]:
    """Hold an exclusive lock beside the record, retrying a held one for up to ``wait`` seconds; raise ``LockHeld`` when another run keeps it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_name(f"{path.name}.lock").open("w") as handle:
        deadline = time.monotonic() + wait
        while True:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError as error:
                if time.monotonic() >= deadline:
                    waited = f" after waiting {wait:g} seconds" if wait else ""
                    raise LockHeld(
                        f"another contribute run is in progress{waited}"
                    ) from error
                time.sleep(_LOCK_POLL_SECONDS)
        yield


def _git_paths(path: Path, *flags: str) -> list[Path] | None:
    """Return the absolute paths ``git rev-parse`` prints for ``flags`` in ``path``, or None when ``path`` is no git checkout."""
    done = subprocess.run(
        [_git(), "-C", str(path), "rev-parse", "--path-format=absolute", *flags],
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode != 0:
        return None
    return [Path(line).resolve() for line in done.stdout.splitlines()]


_COMMON_DIRS: dict[Path, list[Path]] = {}


def _common_dir(repo: Path) -> list[Path]:
    """Return ``repo``'s common git dir, read once per process."""
    if repo not in _COMMON_DIRS:
        found = _git_paths(repo, "--git-common-dir")
        if found is None:
            return []
        _COMMON_DIRS[repo] = found
    return _COMMON_DIRS[repo]


def belongs_to(repo: Path, path: Path) -> bool:
    """Whether ``path`` is the top of a worktree of ``repo``."""
    common = _common_dir(repo)
    link = path / ".git"
    try:
        if link.is_file():
            admin = Path(
                link.read_text(encoding="utf-8").removeprefix("gitdir:").strip()
            )
            back = (admin / "gitdir").read_text(encoding="utf-8").strip()
            return [admin.resolve().parent.parent] == common and Path(
                back
            ).resolve() == link.resolve()
        if link.is_dir():
            return [link.resolve()] == common
    except OSError:
        return False
    found = _git_paths(path, "--show-toplevel", "--git-common-dir")
    return found == [path.resolve(), *common]
