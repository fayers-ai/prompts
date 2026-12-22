"""Test-run receipts bound to a fingerprint of a repo's working tree."""

from __future__ import annotations

import fcntl
import contextlib
import hashlib
import io
import json
import os
import subprocess
import tarfile
import tempfile
import uuid
from collections.abc import Callable, Generator, Iterable
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING

from .. import home
from ..common.jsonfile import write_json_atomic

if TYPE_CHECKING:
    from .commit_guard import _TestRun

PROBE_TIMEOUT_SECONDS = 5
REVIEWED = "\0reviewed"
REVIEW_SCOPED = "\0review scoped"
REVIEW_FINDINGS = "\0review findings"
REVIEW_DECLINED = "\0review declined"
REVIEW_MESSAGE_FINDINGS = "\0review message findings"
REVIEW_NAMED = "\0review named"
REVIEWED_BY = "\0reviewed by"
REVIEW_RECEIPTS = {
    "scope": REVIEW_SCOPED,
    "clean": REVIEWED,
    "findings": REVIEW_FINDINGS,
    "declined": REVIEW_DECLINED,
    "message-findings": REVIEW_MESSAGE_FINDINGS,
    "named": REVIEW_NAMED,
}
FINDINGS_REFUSED = 2
_REVIEWS_KEPT = 64
RECEIPTS_KEPT = 1024


def _git(toplevel: Path, *args: str) -> str | None:
    """Return the output of a git command in `toplevel`, or None when it fails."""
    ran = subprocess.run(
        ["git", "-C", str(toplevel), *args], capture_output=True, check=False
    )
    return os.fsdecode(ran.stdout) if ran.returncode == 0 else None


def _tool_version(tool: str, toplevel: Path) -> bytes | None:
    """Return the output of `<tool> --version` run in the repo, or None where it fails or takes over the probe timeout."""
    try:
        ran = subprocess.run(
            [tool, "--version"],
            capture_output=True,
            check=False,
            cwd=toplevel,
            timeout=PROBE_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return ran.stdout + ran.stderr if ran.returncode == 0 else None


def _ref_content(
    toplevel: Path, ref: str, mode: str, sha: str, name: str
) -> bytes | None:
    """Return the content `tree_fingerprint` hashes for a file of a ref's tree, or None where git fails."""
    if mode == "160000":
        return b"commit\0" + sha.encode() + b"\n"
    ran = subprocess.run(
        [
            "git",
            "-C",
            str(toplevel),
            "cat-file",
            *(["blob", sha] if mode == "120000" else ["--filters", f"{ref}:{name}"]),
        ],
        capture_output=True,
        check=False,
    )
    if ran.returncode:
        return None
    if mode == "120000":
        return b"link\0" + ran.stdout
    return b"file" + (b"x" if mode == "100755" else b"-") + b"\0" + ran.stdout


def _ref_fingerprint(toplevel: Path, ref: str, tools: Iterable[str]) -> str:
    """Hash the tree of `ref` as `tree_fingerprint` hashes a clean checkout of it."""
    listed = _git(toplevel, "ls-tree", "-r", "-z", "--full-tree", f"{ref}^{{tree}}")
    if listed is None:
        return uuid.uuid4().hex
    digest = hashlib.sha256()
    for tool in sorted(set(tools)):
        version = _tool_version(tool, toplevel)
        if version is None:
            return uuid.uuid4().hex
        digest.update(b"tool\0" + tool.encode() + b"\0" + version + b"\0")
    entries = []
    for line in filter(None, listed.split("\0")):
        meta, name = line.split("\t", 1)
        mode, _, sha = meta.split()
        entries.append((name, mode, sha))
    for name, mode, sha in sorted(entries):
        content = _ref_content(toplevel, ref, mode, sha, name)
        if content is None:
            return uuid.uuid4().hex
        digest.update(os.fsencode(name) + b"\0" + hashlib.sha256(content).digest())
    return digest.hexdigest()


def pushed_refs(toplevel: Path, sources: set[str]) -> list[str | None]:
    """Return each source a push sends, sources first, then None for the checked-out commit and for a source that is not a commit, without repeats."""
    head = _git(toplevel, "rev-parse", "--verify", "-q", "HEAD^{commit}")
    refs: list[str | None] = []
    for source in sorted(sources):
        pushed = _git(toplevel, "rev-parse", "--verify", "-q", f"{source}^{{commit}}")
        ref = source if pushed and pushed != head else None
        if ref not in refs:
            refs.append(ref)
    return sorted(refs, key=lambda ref: ref is None) or [None]


@contextlib.contextmanager
def ref_tree(toplevel: Path, ref: str) -> Generator[Path]:
    """Yield a temporary directory holding the files of the tree of `ref`."""
    archive = subprocess.run(
        ["git", "-C", str(toplevel), "archive", "--format=tar", ref],
        capture_output=True,
        check=False,
    )
    with tempfile.TemporaryDirectory() as directory:
        if archive.returncode == 0:
            with tarfile.open(fileobj=io.BytesIO(archive.stdout)) as tar:
                tar.extractall(directory, filter="tar")
        yield Path(directory)


def ref_gate(toplevel: Path, ref: str) -> _TestRun | None:
    """Return the test run the tree of `ref` detects, or None."""
    from .commit_guard import _detected_gate

    with ref_tree(toplevel, ref) as tree:
        return _detected_gate(tree, set())


def tree_fingerprint(
    toplevel: Path, tools: Iterable[str] = (), ref: str | None = None
) -> str:
    """Hash the path, kind, executable bit and content of every tracked and untracked file that is not ignored, and the version of each tool.

    A submodule counts by the commit its checkout is on. A failed git call or tool
    version probe gives a random hash, so no receipt ever matches it. With `ref`,
    hash that ref's tree as a clean checkout of it would hash.
    """
    if ref is not None:
        return _ref_fingerprint(toplevel, ref, tools)
    staged = _git(toplevel, "ls-files", "-z", "--stage")
    others = _git(toplevel, "ls-files", "-z", "--others", "--exclude-standard")
    if staged is None or others is None:
        return uuid.uuid4().hex
    names = {name for name in others.split("\0") if name}
    submodules = set()
    for line in filter(None, staged.split("\0")):
        meta, name = line.split("\t", 1)
        names.add(name)
        if meta.startswith("160000"):
            submodules.add(name)
    digest = hashlib.sha256()
    for tool in sorted(set(tools)):
        version = _tool_version(tool, toplevel)
        if version is None:
            return uuid.uuid4().hex
        digest.update(b"tool\0" + tool.encode() + b"\0" + version + b"\0")
    for name in sorted(names):
        path = toplevel / name
        if name in submodules:
            head = _git(path, "rev-parse", "HEAD")
            if head is None:
                return uuid.uuid4().hex
            content = b"commit\0" + head.encode()
        elif path.is_symlink():
            content = b"link\0" + os.fsencode(os.readlink(path))
        elif path.is_file():
            executable = b"x" if os.access(path, os.X_OK) else b"-"
            content = b"file" + executable + b"\0" + path.read_bytes()
        else:
            continue
        digest.update(os.fsencode(name) + b"\0" + hashlib.sha256(content).digest())
    return digest.hexdigest()


def _review_base(toplevel: Path) -> str:
    """Return the default branch of the `upstream` remote where a fork has one, else `origin/HEAD`, so a rebase onto it keeps the key."""
    default = _git(toplevel, "rev-parse", "--abbrev-ref", "origin/HEAD")
    for ref in (
        "upstream/HEAD",
        f"upstream/{default.strip().removeprefix('origin/')}" if default else "",
    ):
        if ref and _git(toplevel, "rev-parse", "--verify", "-q", ref) is not None:
            return ref
    return "origin/HEAD"


def review_key(toplevel: Path, rev: str = "HEAD") -> str:
    """Return the stable patch-id of the diff from the merge-base of the base branch and the revision to it, "" for an empty diff, or a random value where git fails.

    The base branch is `upstream`'s default branch in a fork, else `origin/HEAD`.
    """
    base = _git(toplevel, "merge-base", _review_base(toplevel), rev)
    return _patch_id(toplevel, base.strip(), rev) if base else uuid.uuid4().hex


def _patch_id(toplevel: Path, *diff_args: str) -> str:
    """Return the stable patch-id of `git diff` with the arguments, "" for an empty diff, or a random value where git fails."""
    diff = subprocess.run(
        ["git", "-C", str(toplevel), "diff", *diff_args],
        capture_output=True,
        check=False,
    )
    if diff.returncode:
        return uuid.uuid4().hex
    if not diff.stdout:
        return ""
    patch = subprocess.run(
        ["git", "-C", str(toplevel), "patch-id", "--stable"],
        input=diff.stdout,
        capture_output=True,
        check=False,
    )
    ids = os.fsdecode(patch.stdout).split()
    return ids[0] if patch.returncode == 0 and ids else uuid.uuid4().hex


def review_store(toplevel: Path) -> Path:
    """Return the git common dir of the repo, which keys its reviews so its worktrees share them."""
    common = _git(toplevel, "rev-parse", "--path-format=absolute", "--git-common-dir")
    return Path(common.strip()) if common else toplevel


def _add_id(key: str, old: str | None) -> str:
    """Return the stored list of review keys with ``key`` added last, keeping the latest ones."""
    ids = [id_ for id_ in json.loads(old or "[]") if id_ != key]
    return json.dumps([*ids, key][-_REVIEWS_KEPT:])


def add_review(
    toplevel: Path, key: str, commands: Iterable[str] = (REVIEW_SCOPED, REVIEWED)
) -> None:
    """Store the review key under each command for the repo and its worktrees."""
    for command in commands:
        ReceiptStore().update(review_store(toplevel), command, partial(_add_id, key))


def add_clean_review(
    toplevel: Path,
    key: str,
    by: dict[str, str],
    commands: Iterable[str] = (REVIEW_SCOPED, REVIEWED),
) -> None:
    """Store the clean review key under each command, and ``by`` with the reviewed HEAD sha under `REVIEWED_BY`."""
    add_review(toplevel, key, commands)
    sha = (_git(toplevel, "rev-parse", "HEAD") or "").strip()
    reviewer = partial(_add_by, key, {**by, "sha": sha})
    ReceiptStore().update(review_store(toplevel), REVIEWED_BY, reviewer)


def _drop_id(key: str, old: str | None) -> str:
    """Return the stored list of review keys without ``key``."""
    return json.dumps([id_ for id_ in json.loads(old or "[]") if id_ != key])


def has_findings(toplevel: Path, key: str, rev: str = "HEAD") -> bool:
    """Report whether a review of the diff with this key left findings, or a commit of the revision still has a message a review flagged."""
    from .review.commits import flagged_messages, range_shas

    stored = ReceiptStore().stored(review_store(toplevel), REVIEW_FINDINGS)
    return key in json.loads(stored or "[]") or flagged_messages(
        toplevel, range_shas(toplevel, rev)
    )


def record_review(directory: Path, command: str, commit: str = "") -> int:
    """Store the review key of the repo holding the directory under the command, returning the exit code.

    With ``commit``, store the review of that commit's diff instead.

    The `declined` and `named` receipts clear the findings and stores a clean one. The code is 1 outside a repo, and `FINDINGS_REFUSED` for a clean receipt on a diff whose review left findings.
    """
    toplevel = _git(directory, "rev-parse", "--show-toplevel")
    if not toplevel:
        return 1
    top = Path(toplevel.strip())
    from .review import commits

    if command == REVIEW_MESSAGE_FINDINGS:
        return commits.record_message_findings(top, commit or "HEAD")
    if commit:
        return commits.record_commit_review(top, command, commit)
    key = review_key(top)
    if command == REVIEWED and has_findings(top, key):
        return FINDINGS_REFUSED
    named = command == REVIEW_NAMED
    if command in {REVIEW_DECLINED, REVIEW_NAMED}:
        ReceiptStore().update(
            review_store(top), REVIEW_FINDINGS, partial(_drop_id, key)
        )
        commits.drop_messages(top, commits.range_shas(top))
        command = REVIEWED
    if command == REVIEWED:
        by = {"session": shell_session(), **({"named": "1"} if named else {})}
        add_clean_review(top, key, by, [command])
    else:
        add_review(top, key, [command])
    return 0


def shell_session() -> str:
    """Return the id of the pi session running this shell command, empty outside pi."""
    return os.environ.get("PI_SESSION_ID", "")


def _add_by(key: str, by: dict[str, str], old: str | None) -> str:
    """Return the stored map of review keys to their clean review, with ``key`` last."""
    reviews = {id_: was for id_, was in json.loads(old or "{}").items() if id_ != key}
    return json.dumps(dict([*reviews.items(), (key, by)][-_REVIEWS_KEPT:]))


def review_by(toplevel: Path, rev: str = "HEAD") -> dict[str, str]:
    """Return the reviewer and sha of the clean review of the revision's diff, empty where none is stored."""
    key = review_key(toplevel, rev)
    receipts = ReceiptStore()
    if key not in json.loads(receipts.stored(review_store(toplevel), REVIEWED) or "[]"):
        return {}
    return _review_by(toplevel, key)


def _review_by(toplevel: Path, key: str) -> dict[str, str]:
    stored = ReceiptStore().stored(review_store(toplevel), REVIEWED_BY)
    by: dict[str, str] = json.loads(stored or "{}").get(key, {})
    return by


def _self_written(by: dict[str, str], session: str) -> bool:
    """Report whether ``session`` wrote the clean review ``by``, a review that only names rare findings counting even then."""
    return bool(session) and by.get("session") == session and not by.get("named")


def reviewed(toplevel: Path, rev: str = "HEAD", session: str = "") -> bool:
    """Report whether the revision's diff against `origin/HEAD` is empty, has both a scope and a clean review receipt, the clean one from a session other than a given ``session``, or has a clean commit review for each of its commits.

    shortcut: a repo without `origin/HEAD` counts as reviewed, upgrade when such a repo pushes PRs unreviewed.
    """
    from .review.commits import uncovered_commits

    if _git(toplevel, "rev-parse", "--verify", "-q", "origin/HEAD") is None:
        return True
    key = review_key(toplevel, rev)
    store, receipts = review_store(toplevel), ReceiptStore()
    return (
        not key
        or (
            not has_findings(toplevel, key, rev)
            and all(
                key in json.loads(receipts.stored(store, command) or "[]")
                for command in (REVIEW_SCOPED, REVIEWED)
            )
            and not _self_written(_review_by(toplevel, key), session)
        )
        or (
            not has_findings(toplevel, key, rev)
            and not uncovered_commits(toplevel, rev, session)
        )
    )


def push_order(gate: str) -> str:
    """Return the fixed commit and push order, starting with the repo's test gate."""
    return f"Order: git commit, {gate}, pr-review receipts, git push."


def _key(toplevel: Path, command: str) -> str:
    """Return the receipt key of a repo, or of one command run in it."""
    return f"{toplevel}\0{command}" if command else str(toplevel)


class ReceiptStore:
    """Remembers the tree fingerprint at each repo's last passing test run."""

    def __init__(self, path: Path | None = None) -> None:
        self._path = path or home.data_dir("receipts.json")

    def _read(self) -> dict[str, str]:
        if not self._path.exists():
            return {}
        try:
            receipts: dict[str, str] = json.loads(
                self._path.read_text(encoding="utf-8")
            )
        except json.JSONDecodeError:
            return {}
        return receipts

    def record(self, toplevel: Path, fingerprint: str, command: str = "") -> None:
        """Store the fingerprint of a passing test run in the repo, or of its run of the command."""
        self.update(toplevel, command, lambda _: fingerprint)

    def update(
        self, toplevel: Path, command: str, change: Callable[[str | None], str]
    ) -> str | None:
        """Replace the value stored for the repo, or for the command run in it, with ``change`` of it, and return the old value.

        It holds a lock so parallel sessions keep each other's values, and keeps only the latest-written receipts.
        """
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with self._path.with_name(f"{self._path.name}.lock").open("w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            receipts = self._read()
            old = receipts.pop(_key(toplevel, command), None)
            receipts[_key(toplevel, command)] = change(old)
            write_json_atomic(self._path, dict(list(receipts.items())[-RECEIPTS_KEPT:]))
            return old

    def stored(self, toplevel: Path, command: str = "") -> str | None:
        """Return the value stored for the repo, or for the command run in it, or None."""
        return self._read().get(_key(toplevel, command))

    def fresh(self, toplevel: Path, fingerprint: str, command: str = "") -> bool:
        """Report whether the last passing test run in the repo, or of the command, saw this fingerprint."""
        return self.stored(toplevel, command) == fingerprint

    def fresh_all(
        self, toplevel: Path, fingerprints: list[str], command: str = ""
    ) -> bool:
        """Report whether the last passing test run saw every one of the fingerprints."""
        return all(self.fresh(toplevel, f, command) for f in fingerprints)


def gate_label(toplevel: Path) -> str:
    """Return the label of the repo's test run, or a generic name where it has none."""
    from .commit_guard import _test_gate

    gate = _test_gate(toplevel)
    return gate.label if gate and gate.label else "the tests"
