import json
from pathlib import Path
from unittest.mock import patch

from conftest import run_capturing_exit
import pytest
from support.git_repo import git

from llm_prompts import cli
from llm_prompts.guards import receipts
from llm_prompts.guards.push import review_block
from llm_prompts.guards.receipts import ReceiptStore


def test_the_store_keeps_only_the_latest_receipts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(receipts, "RECEIPTS_KEPT", 3)
    store = ReceiptStore(tmp_path / "receipts.json")
    for index in range(5):
        store.record(Path(f"/repo{index}"), str(index))
    store.record(Path("/repo2"), "again")
    assert list(json.loads((tmp_path / "receipts.json").read_text())) == [
        "/repo3",
        "/repo4",
        "/repo2",
    ]


@pytest.mark.real_io
def test_a_rebase_onto_the_upstream_branch_keeps_the_review_key(
    tmp_path: Path,
) -> None:
    def commit(name: str) -> None:
        (tmp_path / name).write_text(name)
        git(tmp_path, "add", name)
        git(tmp_path, "commit", "-qm", name)

    git(tmp_path, "init", "-qb", "main")
    commit("base")
    git(tmp_path, "update-ref", "refs/remotes/origin/main", "HEAD")
    git(
        tmp_path, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main"
    )
    git(tmp_path, "checkout", "-qb", "feat")
    commit("mine")
    before = receipts.review_key(tmp_path)
    git(tmp_path, "checkout", "-q", "main")
    commit("theirs")
    git(tmp_path, "update-ref", "refs/remotes/upstream/main", "HEAD")
    git(tmp_path, "checkout", "-q", "feat")
    git(tmp_path, "rebase", "-q", "upstream/main")
    assert receipts.review_key(tmp_path) == before


@pytest.mark.real_io
def test_a_clean_receipt_names_its_session_and_sha_and_does_not_count_for_that_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    git(tmp_path, "init", "-qb", "main")
    (tmp_path / "a").write_text("a")
    git(tmp_path, "add", "a")
    git(tmp_path, "commit", "-qm", "base")
    git(tmp_path, "update-ref", "refs/remotes/origin/main", "HEAD")
    git(
        tmp_path, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main"
    )
    (tmp_path / "a").write_text("b")
    git(tmp_path, "commit", "-qam", "mine")
    monkeypatch.setenv("PI_SESSION_ID", "reviewer")
    for command in (receipts.REVIEW_SCOPED, receipts.REVIEWED):
        assert receipts.record_review(tmp_path, command) == 0
    head = git(tmp_path, "rev-parse", "HEAD")
    assert receipts.review_by(tmp_path) == {"session": "reviewer", "sha": head}
    assert receipts.reviewed(tmp_path, session="pusher")
    assert not receipts.reviewed(tmp_path, session="reviewer")


@pytest.mark.real_io
def test_a_named_receipt_counts_for_its_own_session_but_a_declined_one_does_not(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    git(tmp_path, "init", "-qb", "main")
    (tmp_path / "a").write_text("a")
    git(tmp_path, "add", "a")
    git(tmp_path, "commit", "-qm", "base")
    git(tmp_path, "update-ref", "refs/remotes/origin/main", "HEAD")
    git(
        tmp_path, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main"
    )
    (tmp_path / "a").write_text("b")
    git(tmp_path, "commit", "-qam", "mine")
    monkeypatch.setenv("PI_SESSION_ID", "pusher")
    receipts.record_review(tmp_path, receipts.REVIEW_SCOPED)
    receipts.record_review(tmp_path, receipts.REVIEW_DECLINED)
    assert not receipts.reviewed(tmp_path, session="pusher")
    receipts.record_review(tmp_path, receipts.REVIEW_NAMED)
    assert receipts.reviewed(tmp_path, session="pusher")


def _feature_branch(repo: Path, names: list[str]) -> list[str]:
    """Return the shas of one commit per name on a `feat` branch off `origin/HEAD`."""

    def commit(name: str) -> str:
        (repo / name).write_text(name)
        git(repo, "add", name)
        git(repo, "commit", "-qm", name)
        return git(repo, "rev-parse", "HEAD")

    git(repo, "init", "-qb", "main")
    commit("base")
    git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    git(repo, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
    git(repo, "checkout", "-qb", "feat")
    return [commit(name) for name in names]


def _review_commit(
    repo: Path, monkeypatch: pytest.MonkeyPatch, sha: str, *commands: str
) -> None:
    monkeypatch.chdir(repo)
    for command in commands:
        with patch(
            "sys.argv", ["fai-prompts", "review-receipt", command, "--commit", sha]
        ):
            assert run_capturing_exit(cli.main) is None


@pytest.mark.real_io
def test_a_branch_whose_every_commit_has_a_clean_commit_review_counts_as_reviewed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    c1, c2 = _feature_branch(tmp_path, ["one", "two"])
    monkeypatch.setenv("PI_SESSION_ID", "reviewer")
    for sha in (c1, c2):
        _review_commit(tmp_path, monkeypatch, sha, "scope", "clean")
    assert receipts.reviewed(tmp_path, session="pusher")
    assert not receipts.reviewed(tmp_path, session="reviewer")
    git(tmp_path, "checkout", "-q", "main")
    (tmp_path / "other").write_text("other")
    git(tmp_path, "add", "other")
    git(tmp_path, "commit", "-qm", "other")
    git(tmp_path, "update-ref", "refs/remotes/origin/main", "main")
    git(tmp_path, "checkout", "-q", "feat")
    git(tmp_path, "merge", "-q", "--no-edit", "main")
    assert receipts.reviewed(tmp_path, session="pusher")


@pytest.mark.real_io
def test_whole_diff_findings_are_not_overridden_by_clean_commit_reviews(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    c1, c2 = _feature_branch(tmp_path, ["one", "two"])
    monkeypatch.setenv("PI_SESSION_ID", "reviewer")
    for sha in (c1, c2):
        _review_commit(tmp_path, monkeypatch, sha, "scope", "clean")
    with patch("sys.argv", ["fai-prompts", "review-receipt", "findings"]):
        assert run_capturing_exit(cli.main) is None
    assert not receipts.reviewed(tmp_path, session="pusher")
    assert "Or review each commit" not in review_block.missing_receipts(
        tmp_path, "HEAD", None, "pusher"
    )


@pytest.mark.real_io
def test_a_commit_without_a_commit_review_is_named_and_blocks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    c1, c2, c3 = _feature_branch(tmp_path, ["one", "two", "three"])
    monkeypatch.setenv("PI_SESSION_ID", "reviewer")
    for sha in (c1, c2):
        _review_commit(tmp_path, monkeypatch, sha, "scope", "clean")
    assert not receipts.reviewed(tmp_path, session="pusher")
    assert c3[:12] in review_block.missing_receipts(tmp_path, "HEAD", None, "pusher")
