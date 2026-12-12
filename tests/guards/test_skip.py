"""Tests that CommitGuard turns a repeat test run into a skip note."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest
from support.git_repo import git

from llm_prompts.guards.commit.gate_run import _run_fingerprint, _run_key
from llm_prompts.guards.commit_guard import _SKIPPED_RUN, CommitGuard
from llm_prompts.guards.receipts import ReceiptStore


@pytest.fixture
def repos(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, just_on_path: None
) -> tuple[Path, Path]:
    """Return a repo `a` with a fresh receipt and a repo `b` without one."""
    monkeypatch.setenv("CLINE_HOOKS_FRONTEND", "pi")
    monkeypatch.delenv("PI_CONTEXT_TEST_CMD", raising=False)
    for name in "ab":
        (repo := tmp_path / name).mkdir()
        (repo / "justfile").write_text("default:\n", encoding="utf-8")
        for args in (("init", "-q"), ("add", "-A"), ("commit", "-qm", "x")):
            git(repo, *args)
    a = tmp_path / "a"
    ReceiptStore().record(a, _run_fingerprint(a), _run_key(a, str(a), ["just"]))
    return a, tmp_path / "b"


def _run(session: Path, command: str) -> str | None:
    result = CommitGuard().on_hook(
        "PreShell",
        logger=logging.getLogger("t"),
        workspace_roots=[str(session)],
        command=command,
    )
    return (
        str(result.updated_input["command"])
        if result and result.updated_input
        else None
    )


@pytest.mark.real_io
@pytest.mark.parametrize(
    ("command", "session", "expected"),
    [
        ("just > out.log 2>&1", "a", "{skip} > out.log 2>&1"),
        ("cd {a} && just", "b", "cd {a} && {skip}"),
        ("cd {a} && just > out.log", "b", "cd {a} && {skip} > out.log"),
        ("cd {a} && just | cat", "a", None),
        ("cd {a} && ls && just", "a", None),
        ("cd {b} && just", "a", None),
        ("cd ~ && just", "a", None),
    ],
)
def test_a_fresh_run_skips_keeping_its_cd_and_redirect(
    repos: tuple[Path, Path], command: str, session: str, expected: str | None
) -> None:
    a, b = repos
    fill: dict[str, Path | str] = {"a": a, "b": b, "skip": _SKIPPED_RUN}
    assert _run(Path(fill[session]), command.format(**fill)) == (
        expected and expected.format(**fill)
    )


@pytest.mark.real_io
@pytest.mark.parametrize(
    ("command", "expected"),
    [
        (
            "f=$(mktemp) && echo $f && just > $f 2>&1; echo exit=$?",
            "f=$(mktemp) && echo $f && {skip} > $f 2>&1; echo exit=$?",
        ),
        ("just > out.log 2>&1; echo exit=$?", "{skip} > out.log 2>&1; echo exit=$?"),
        ("just > out.log 2>&1; rm -r build", None),
        ("f=$(mktemp) && rm -r build && just > $f 2>&1; echo exit=$?", None),
    ],
)
def test_a_wrapped_run_skips_keeping_its_wrapper(
    repos: tuple[Path, Path], command: str, expected: str | None
) -> None:
    assert _run(repos[0], command) == (expected and expected.format(skip=_SKIPPED_RUN))
