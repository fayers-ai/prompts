from __future__ import annotations

from typing import TYPE_CHECKING

from llm_prompts.github import ready_wait

if TYPE_CHECKING:
    from pathlib import Path

    import pytest


def test_a_strict_session_with_an_unfetched_head_reports_the_fetch_failure(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(ready_wait, "_fetch_head", lambda *_args: "")
    monkeypatch.setattr("llm_prompts.github.api.base_repo", lambda _repo: ("a", "b"))
    monkeypatch.setattr(ready_wait, "reviewed", lambda *_args: False)
    monkeypatch.setattr(ready_wait, "guards_active", lambda: True)
    monkeypatch.setattr(ready_wait, "configured", lambda _key: True)

    (reason,) = ready_wait.post_local_review(tmp_path, "a", "b", 7)

    assert "fetching its head failed" in reason
    assert "unfetched" not in reason


def test_a_strict_ready_outside_a_checkout_uses_a_recorded_checkout_of_the_repo(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from llm_prompts.git import worktrees

    record = tmp_path / "record.json"
    monkeypatch.setenv(worktrees.RECORD_ENV, str(record))
    known = tmp_path / "known"
    known.mkdir()
    worktrees.save_entries(
        record,
        [
            worktrees.WorktreeEntry(
                str(known), "br", str(tmp_path / "gone"), 7, None, None
            )
        ],
    )
    seen: list[Path] = []

    def review_head(repo: Path, *_args: object) -> list[str]:
        seen.append(repo)
        return []

    monkeypatch.setattr(ready_wait, "_review_head", review_head)
    monkeypatch.setattr(
        "llm_prompts.github.api.base_repo",
        lambda repo: ("a", "b") if repo == known else ("x", "y"),
    )
    monkeypatch.setattr(ready_wait, "guards_active", lambda: True)
    monkeypatch.setattr(ready_wait, "configured", lambda _key: True)

    assert ready_wait.post_local_review(tmp_path, "a", "b", 7) == []
    assert seen == [known]

    worktrees.save_entries(record, [])
    (reason,) = ready_wait.post_local_review(tmp_path, "a", "b", 7)
    assert "fai-prompts contribute ready --repo a/b" in reason
