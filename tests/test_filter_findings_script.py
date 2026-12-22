"""Tests for the pr-review skill's severity filter script."""

from __future__ import annotations

import io
import json
import os
from pathlib import Path
from types import ModuleType
from typing import Any
from unittest.mock import patch

import pytest
from conftest import FakeSubprocess, load_skill_script, run_capturing_exit

from llm_prompts import cli


@pytest.fixture
def mod() -> ModuleType:
    """Load the filter_findings script as a module."""
    return load_skill_script("pr-review", "filter_findings.py")


def _run(
    mod: ModuleType, capsys: pytest.CaptureFixture[str], stdin: str, *args: str
) -> tuple[int, str]:
    with (
        patch("sys.argv", ["filter_findings.py", *args]),
        patch("sys.stdin", io.StringIO(stdin)),
    ):
        code = mod.main()
    return code, capsys.readouterr().out


def test_drops_findings_below_severity_three(
    mod: ModuleType,
    capsys: pytest.CaptureFixture[str],
    fake_subprocess: FakeSubprocess,
) -> None:
    kept = {"severity": 3, "path": "a.py:1", "text": "keep"}
    dropped = {"severity": 4, "path": "b.py:2", "text": "drop"}
    code, out = _run(mod, capsys, json.dumps([kept, dropped]))
    assert code == 0
    assert json.loads(out) == [kept]


def test_sorts_kept_findings_most_severe_first(
    mod: ModuleType,
    capsys: pytest.CaptureFixture[str],
    fake_subprocess: FakeSubprocess,
) -> None:
    findings = [{"severity": s} for s in (3, 1, 2)]
    _, out = _run(mod, capsys, json.dumps(findings))
    assert [f["severity"] for f in json.loads(out)] == [1, 2, 3]


@pytest.mark.parametrize(
    "stdin",
    [
        "not json",
        '{"severity": 1}',
        '[{"severity": 0}]',
        '[{"severity": 6}]',
        '[{"severity": "2"}]',
        '[{"severity": true}]',
        '[{"path": "a.py:1"}]',
    ],
)
def test_bad_input_exits_one_without_output(
    mod: ModuleType, capsys: pytest.CaptureFixture[str], stdin: str
) -> None:
    code, out = _run(mod, capsys, stdin)
    assert code == 1
    assert out == ""


def test_scope_prints_every_diff_and_untracked_paths(
    mod: ModuleType,
    capsys: pytest.CaptureFixture[str],
    fake_subprocess: FakeSubprocess,
) -> None:
    fake_subprocess.on("merge-base", "--is-ancestor", "@{u}", "HEAD", returncode=0)
    fake_subprocess.on("diff", "HEAD", stdout="uncommitted diff\n")
    fake_subprocess.on("diff", "@{u}...HEAD", stdout="unpushed diff\n")
    fake_subprocess.on("diff", "origin/main...HEAD", stdout="base diff\n")
    fake_subprocess.on("gh", "pr", "view", stdout="main\n")
    fake_subprocess.on(
        "ls-files", "--others", "--exclude-standard", "--", ":/", stdout="a.py\n"
    )
    code, out = _run(mod, capsys, "", "--scope")
    assert code == 0
    for text in ("uncommitted diff", "unpushed diff", "base diff", "a.py"):
        assert text in out


def test_scope_without_upstream_or_pr_diffs_against_default_branch(
    mod: ModuleType,
    capsys: pytest.CaptureFixture[str],
    fake_subprocess: FakeSubprocess,
) -> None:
    fake_subprocess.on("rev-parse", "--abbrev-ref", "@{u}", returncode=128)
    fake_subprocess.on("gh", "pr", "view", returncode=1)
    fake_subprocess.on("symbolic-ref", stdout="origin/dev\n")
    fake_subprocess.on("diff", "origin/dev...HEAD", stdout="base diff\n")
    code, out = _run(mod, capsys, "", "--scope")
    assert code == 0
    assert out.count("base diff") == 1
    assert not fake_subprocess.matching("diff", "@{u}...HEAD")


def test_scope_skips_unpushed_commits_after_a_rebase_off_the_pushed_tip(
    mod: ModuleType,
    capsys: pytest.CaptureFixture[str],
    fake_subprocess: FakeSubprocess,
) -> None:
    fake_subprocess.on("rev-parse", "--abbrev-ref", "@{u}", stdout="origin/feat\n")
    fake_subprocess.on("merge-base", "--is-ancestor", "@{u}", "HEAD", returncode=1)
    fake_subprocess.on("gh", "pr", "view", returncode=1)
    fake_subprocess.on("symbolic-ref", stdout="origin/main\n")
    code, out = _run(mod, capsys, "", "--scope")
    assert code == 0
    assert "## Unpushed commits" not in out
    assert not fake_subprocess.matching("diff", "@{u}...HEAD")


def test_scope_keeps_default_branch_diff_when_pr_targets_another_branch(
    mod: ModuleType,
    capsys: pytest.CaptureFixture[str],
    fake_subprocess: FakeSubprocess,
) -> None:
    fake_subprocess.on("rev-parse", "--abbrev-ref", "@{u}", returncode=128)
    fake_subprocess.on("gh", "pr", "view", stdout="dev\n")
    fake_subprocess.on("symbolic-ref", stdout="origin/main\n")
    fake_subprocess.on("diff", "origin/dev...HEAD", stdout="pr base diff\n")
    fake_subprocess.on("diff", "origin/main...HEAD", stdout="default branch diff\n")
    code, out = _run(mod, capsys, "", "--scope")
    assert code == 0
    assert "pr base diff" in out
    assert "default branch diff" in out


def test_scope_git_failure_exits_one_with_one_line_message(
    mod: ModuleType,
    capsys: pytest.CaptureFixture[str],
    fake_subprocess: FakeSubprocess,
) -> None:
    fake_subprocess.on("diff", "HEAD", returncode=128, stderr="fatal: not a repo\n")
    with patch("sys.argv", ["filter_findings.py", "--scope"]):
        code = mod.main()
    captured = capsys.readouterr()
    assert code == 1
    assert captured.out == ""
    assert captured.err == "git diff HEAD failed: fatal: not a repo\n"


def test_scope_writes_a_scope_receipt(
    mod: ModuleType,
    capsys: pytest.CaptureFixture[str],
    fake_subprocess: FakeSubprocess,
) -> None:
    _run(mod, capsys, "", "--scope")
    assert fake_subprocess.matching("fai-prompts", "review-receipt", "scope")


class _ClosedPipe(io.StringIO):
    def write(self, text: str) -> int:
        raise BrokenPipeError


@pytest.mark.parametrize("closed_pipe", [False, True], ids=["devnull", "closed-pipe"])
def test_scope_output_nobody_reads_writes_no_receipt(
    mod: ModuleType,
    capsys: pytest.CaptureFixture[str],
    fake_subprocess: FakeSubprocess,
    *,
    closed_pipe: bool,
) -> None:
    with (
        Path(os.devnull).open("w", encoding="utf-8") as devnull,
        patch("sys.argv", ["filter_findings.py", "--scope"]),
        patch("sys.stdout", _ClosedPipe() if closed_pipe else devnull),
    ):
        code = mod.main()
    assert code == 1
    assert not fake_subprocess.matching("fai-prompts", "review-receipt", "scope")
    assert "--scope" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("stdin", "receipts"),
    [
        ("[]", "clean"),
        ('[{"severity": 5}]', "clean"),
        ('[{"severity": 2}]', "findings"),
    ],
)
def test_an_empty_result_writes_a_clean_receipt(
    mod: ModuleType,
    capsys: pytest.CaptureFixture[str],
    fake_subprocess: FakeSubprocess,
    stdin: str,
    receipts: str,
) -> None:
    _run(mod, capsys, stdin)
    assert fake_subprocess.matching("fai-prompts") == [
        ["fai-prompts", "review-receipt", receipts]
    ]


def test_a_declined_finding_is_dropped(
    mod: ModuleType,
    capsys: pytest.CaptureFixture[str],
    fake_subprocess: FakeSubprocess,
) -> None:
    _, out = _run(mod, capsys, '[{"severity": 2, "declined": "by design"}]')
    assert json.loads(out) == []


def test_declining_every_finding_writes_a_declined_receipt(
    mod: ModuleType,
    capsys: pytest.CaptureFixture[str],
    fake_subprocess: FakeSubprocess,
) -> None:
    _run(mod, capsys, '[{"severity": 2, "declined": "by design"}]')
    assert fake_subprocess.matching("fai-prompts") == [
        ["fai-prompts", "review-receipt", "declined"]
    ]


def test_a_blank_declined_reason_keeps_the_finding(
    mod: ModuleType,
    capsys: pytest.CaptureFixture[str],
    fake_subprocess: FakeSubprocess,
) -> None:
    _, out = _run(mod, capsys, '[{"severity": 2, "declined": " "}]')
    assert len(json.loads(out)) == 1


def test_an_empty_list_after_findings_is_refused_with_a_message(
    mod: ModuleType,
    capsys: pytest.CaptureFixture[str],
    fake_subprocess: FakeSubprocess,
) -> None:
    fake_subprocess.on("fai-prompts", returncode=2)
    with (
        patch("sys.argv", ["filter_findings.py"]),
        patch("sys.stdin", io.StringIO("[]")),
    ):
        assert mod.main() == 1
    assert "left findings" in capsys.readouterr().err


@pytest.mark.parametrize(
    "failure", [{"side_effect": FileNotFoundError}, {"returncode": 1}]
)
def test_a_failed_receipt_write_keeps_the_output_and_notes_it(
    mod: ModuleType,
    capsys: pytest.CaptureFixture[str],
    fake_subprocess: FakeSubprocess,
    failure: dict[str, Any],
) -> None:
    fake_subprocess.on("fai-prompts", **failure)
    with (
        patch("sys.argv", ["filter_findings.py"]),
        patch("sys.stdin", io.StringIO("[]")),
    ):
        code = mod.main()
    captured = capsys.readouterr()
    assert code == 0
    assert json.loads(captured.out) == []
    assert captured.err.startswith("Could not store the clean review receipt")


def test_a_failed_receipt_write_shows_the_exit_code_and_stderr(
    mod: ModuleType,
    capsys: pytest.CaptureFixture[str],
    fake_subprocess: FakeSubprocess,
) -> None:
    fake_subprocess.on("fai-prompts", returncode=3, stderr="not a git repo")
    with (
        patch("sys.argv", ["filter_findings.py"]),
        patch("sys.stdin", io.StringIO("[]")),
    ):
        mod.main()
    err = capsys.readouterr().err
    assert "exit code 3" in err
    assert "not a git repo" in err


def test_a_review_receipt_outside_a_repo_fails(
    fake_subprocess: FakeSubprocess,
) -> None:
    fake_subprocess.on("git", returncode=128)
    with patch("sys.argv", ["fai-prompts", "review-receipt", "clean"]):
        assert run_capturing_exit(cli.main) == 1


def test_commit_mode_scopes_one_commit_and_writes_commit_receipts(
    mod: ModuleType,
    capsys: pytest.CaptureFixture[str],
    fake_subprocess: FakeSubprocess,
) -> None:
    fake_subprocess.on("show", "abc", stdout="abc1234 a commit\n")
    fake_subprocess.on("gh", "pr", "view", stdout="main\n")
    code, out = _run(mod, capsys, "", "--scope", "--commit", "abc")
    assert code == 0
    assert "## Commit abc" in out
    assert fake_subprocess.matching("fai-prompts") == [
        ["fai-prompts", "review-receipt", "scope", "--commit", "abc"]
    ]
    fake_subprocess.commands.clear()
    _run(mod, capsys, "[]", "--commit", "abc")
    assert fake_subprocess.matching("fai-prompts") == [
        ["fai-prompts", "review-receipt", "clean", "--commit", "abc"]
    ]


def _big_scope(fake_subprocess: FakeSubprocess) -> None:
    fake_subprocess.on("diff", "HEAD", stdout="".join(f"line {i}\n" for i in range(40)))
    fake_subprocess.on("gh", "pr", "view", stdout="main\n")


def test_scope_pages_a_long_report_and_says_it_was_cut(
    mod: ModuleType,
    capsys: pytest.CaptureFixture[str],
    fake_subprocess: FakeSubprocess,
) -> None:
    _big_scope(fake_subprocess)
    mod.PAGE_BYTES = 100  # type: ignore[attr-defined]
    code, first = _run(mod, capsys, "", "--scope")
    assert code == 0
    pages = int(first.splitlines()[0].split()[-1].rstrip("."))
    assert pages > 1
    assert first.startswith("Page 1 of ")
    assert "Output was cut" in first
    assert "--scope --page 2" in first
    seen = first
    for page in range(2, pages + 1):
        code, out = _run(mod, capsys, "", "--scope", "--page", str(page))
        assert code == 0
        assert out.startswith(f"Page {page} of {pages}.")
        assert ("Output was cut" in out) == (page < pages)
        seen += out
    assert all(f"line {i}\n" in seen for i in range(40))
    assert all(len(p.encode()) < 300 for p in seen.split("Page ")[1:])


def test_scope_writes_the_receipt_only_after_the_last_page(
    mod: ModuleType,
    capsys: pytest.CaptureFixture[str],
    fake_subprocess: FakeSubprocess,
) -> None:
    _big_scope(fake_subprocess)
    mod.PAGE_BYTES = 100  # type: ignore[attr-defined]
    _, first = _run(mod, capsys, "", "--scope")
    pages = int(first.splitlines()[0].split()[-1].rstrip("."))
    assert not fake_subprocess.matching("fai-prompts", "review-receipt", "scope")
    _run(mod, capsys, "", "--scope", "--page", str(pages - 1))
    assert not fake_subprocess.matching("fai-prompts", "review-receipt", "scope")
    _run(mod, capsys, "", "--scope", "--page", str(pages))
    assert fake_subprocess.matching("fai-prompts", "review-receipt", "scope")


def test_scope_hard_splits_an_overlong_line(
    mod: ModuleType,
    capsys: pytest.CaptureFixture[str],
    fake_subprocess: FakeSubprocess,
) -> None:
    fake_subprocess.on("diff", "HEAD", stdout="x" * 500 + "\n")
    fake_subprocess.on("gh", "pr", "view", stdout="main\n")
    mod.PAGE_BYTES = 100  # type: ignore[attr-defined]
    _, first = _run(mod, capsys, "", "--scope")
    assert "Output was cut" in first
    assert len(first.encode()) < 300


def test_scope_page_beyond_the_last_exits_one(
    mod: ModuleType,
    capsys: pytest.CaptureFixture[str],
    fake_subprocess: FakeSubprocess,
) -> None:
    with patch("sys.argv", ["filter_findings.py", "--scope", "--page", "99"]):
        code = mod.main()
    assert code == 1
    assert "page 99" in capsys.readouterr().err.lower()
    assert not fake_subprocess.matching("fai-prompts", "review-receipt", "scope")


def test_a_mixed_review_records_a_code_and_a_message_receipt(
    mod: ModuleType,
    capsys: pytest.CaptureFixture[str],
    fake_subprocess: FakeSubprocess,
) -> None:
    findings = [
        {"severity": 2, "text": "code"},
        {"severity": 2, "text": "subject", "message": "abc123"},
    ]
    _run(mod, capsys, json.dumps(findings))
    assert fake_subprocess.matching("fai-prompts") == [
        ["fai-prompts", "review-receipt", "findings"],
        ["fai-prompts", "review-receipt", "message-findings", "--commit", "abc123"],
    ]


def test_a_message_only_review_under_commit_records_that_commit(
    mod: ModuleType,
    capsys: pytest.CaptureFixture[str],
    fake_subprocess: FakeSubprocess,
) -> None:
    _run(mod, capsys, '[{"severity": 2, "message": true}]', "--commit", "abc123")
    assert fake_subprocess.matching("fai-prompts") == [
        ["fai-prompts", "review-receipt", "message-findings", "--commit", "abc123"]
    ]


def test_a_failed_message_receipt_falls_back_to_the_findings_receipt(
    mod: ModuleType,
    capsys: pytest.CaptureFixture[str],
    fake_subprocess: FakeSubprocess,
) -> None:
    fake_subprocess.on(
        "fai-prompts", "review-receipt", "message-findings", returncode=1
    )
    _run(mod, capsys, '[{"severity": 2, "message": "nope"}]')
    assert fake_subprocess.matching("fai-prompts")[-1] == [
        "fai-prompts",
        "review-receipt",
        "findings",
    ]


@pytest.mark.parametrize(
    ("likelihood", "receipt"), [("rare", "named"), ("likely", "declined")]
)
def test_declined_findings_write_a_named_receipt_only_where_all_are_rare(
    mod: ModuleType,
    capsys: pytest.CaptureFixture[str],
    fake_subprocess: FakeSubprocess,
    likelihood: str,
    receipt: str,
) -> None:
    finding = {"severity": 2, "likelihood": likelihood, "declined": "ships"}
    _run(mod, capsys, json.dumps([finding]))
    assert fake_subprocess.matching("fai-prompts", "review-receipt", receipt)
