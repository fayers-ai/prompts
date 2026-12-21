"""Tests for queuing a ``contribute open`` the open-PR limit refused."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import pytest

from llm_prompts.git import worktrees
from llm_prompts.github import any_repo, contribute
from llm_prompts.github.contribute import open_queue

if TYPE_CHECKING:
    from pathlib import Path


@dataclass
class Gates:
    """The limit block the fake GitHub reports, and the branches it opened."""

    limit: str | None = "limit reached"
    quality: str | None = None
    opened: list[str] = field(default_factory=list)


@pytest.fixture
def gates(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Gates:
    """Fake the git and GitHub calls of ``contribute open``."""
    monkeypatch.setenv(worktrees.RECORD_ENV, str(tmp_path / "record.json"))
    state = Gates()
    monkeypatch.setattr(any_repo, "checkout_of", lambda slug: tmp_path)
    monkeypatch.setattr(
        contribute,
        "_git",
        lambda *args, **kw: {
            "branch": "feat",
            "log": "abc\tfeat: x",
        }.get(args[0], ""),
    )
    monkeypatch.setattr(contribute, "base_ref", lambda checkout: "origin/main")
    monkeypatch.setattr(contribute, "fetch_base", lambda *a: None)
    monkeypatch.setattr(any_repo, "pr_template_or_empty", lambda *a: "")
    monkeypatch.setattr(
        any_repo, "body_report", lambda *a: type("R", (), {"problems": []})()
    )
    monkeypatch.setattr(any_repo, "_stacked_block", lambda *a: None)
    monkeypatch.setattr(contribute, "_review_block", lambda *a: None)
    monkeypatch.setattr(
        "llm_prompts.guards.push.contribute.push_block", lambda *a: state.quality
    )
    monkeypatch.setattr(contribute, "_review_limit_block", lambda *a: state.limit)
    monkeypatch.setattr(contribute, "_git_network", lambda *a, **kw: "")
    monkeypatch.setattr(any_repo, "_record_opened", lambda *a: None)
    monkeypatch.setattr("llm_prompts.guards.pr.undraft.undraft_branch", lambda *a: None)

    def open_pr(
        checkout: Path, base: str, branch: str, *a: object, **kw: object
    ) -> tuple[int, bool]:
        state.opened.append(branch)
        return 7, False

    monkeypatch.setattr(contribute, "_open_pr", open_pr)
    return state


def test_limit_refusal_is_queued_then_opened_once_the_count_drops(
    gates: Gates,
) -> None:
    assert any_repo.run_open("o/r", "why", None, [3]) == 1
    queued = open_queue.load()
    assert [(q.branch, q.closes) for q in queued] == [("feat", (3,))]

    gates.limit = None
    any_repo.drain_open_queue()

    assert gates.opened == ["feat"]
    assert open_queue.load() == []


def test_stacked_branch_is_blocked(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from llm_prompts.git import main_sync

    def read(repo: Path, *args: str, **kw: object) -> str:
        return "tip" if args[0] == "rev-parse" else "5\tfeat: x"

    monkeypatch.setattr(main_sync, "_read", read)
    monkeypatch.setattr(
        main_sync,
        "_open_pr_commits",
        lambda *a: {("5", "feat: x"): [main_sync._OpenPrCommit("s", "other")]},
    )
    assert "another open PR" in (
        any_repo._stacked_block(tmp_path, "origin", "origin/main") or ""
    )


def test_limit_refusal_queues_even_when_the_push_is_rejected(
    gates: Gates, monkeypatch: pytest.MonkeyPatch
) -> None:
    import subprocess

    pushes: list[tuple[str, ...]] = []

    def rejected(*args: str, **kw: object) -> str:
        pushes.append(args)
        raise subprocess.CalledProcessError(1, "git", stderr="non-fast-forward")

    monkeypatch.setattr(contribute, "_git_network", rejected)

    assert any_repo.run_open("o/r", "why", None, [3]) == 1

    assert [q.branch for q in open_queue.load()] == ["feat"]
    assert "--force-with-lease=feat" in pushes[0]


def test_open_pushes_nothing_while_the_push_gate_blocks(
    gates: Gates, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    gates.limit = None
    gates.quality = "MUST fix these code-quality findings before git push"
    pushed: list[object] = []
    monkeypatch.setattr(contribute, "_git_network", lambda *a, **kw: pushed.append(a))

    assert any_repo.run_open("o/r", "why", None, []) == 1

    assert pushed == []
    assert gates.opened == []
    assert "code-quality findings" in capsys.readouterr().err


def test_open_refuses_a_title_that_is_not_conventional(
    gates: Gates,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    gates.limit = None
    monkeypatch.setattr(
        "llm_prompts.github.pr_title.subprocess.run",
        lambda *a, **kw: type("R", (), {"stdout": "feat: x\nfix: y\n"})(),
    )

    assert any_repo.run_open("o/r", "why", "Add a thing", []) == 1

    assert gates.opened == []
    assert "type(scope): subject" in capsys.readouterr().err
