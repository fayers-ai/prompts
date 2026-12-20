import json
from pathlib import Path

import pytest
from support.git_repo import git

from llm_prompts.guards import receipts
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
