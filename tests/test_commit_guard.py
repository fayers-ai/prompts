"""Tests for the commit receipt guard."""

from __future__ import annotations

import contextlib
import json
import logging
import multiprocessing
import os
import shutil
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from unittest.mock import patch

import pytest
from cline_hooks.core.plugin import HookResult
from conftest import run_capturing_exit

from llm_prompts import cli
from llm_prompts.git.main_sync import KEPT_STASH, saved_conflicts
from llm_prompts.guards import commit_guard
from llm_prompts.guards.commit.gates import uncounted
from llm_prompts.guards.commit_guard import CommitGuard
from llm_prompts.guards.primary_checkout import PrimaryCheckoutGuard
from llm_prompts.guards.push.submission import submissions
from llm_prompts.guards.receipts import (
    FINDINGS_REFUSED,
    REVIEW_DECLINED,
    REVIEW_FINDINGS,
    REVIEW_MESSAGE_FINDINGS,
    REVIEW_SCOPED,
    REVIEWED,
    ReceiptStore,
    has_findings,
    record_review,
    review_by,
    review_key,
    reviewed,
    tree_fingerprint,
)
from llm_prompts.guards.review.commits import record_commit_review, uncovered_commits

LOGGER = logging.getLogger("test")
RunHook = Callable[..., HookResult | None]


@pytest.fixture
def fresh_submissions() -> Iterator[None]:
    """Read the submission commands again, before and after the test."""
    submissions.cache_clear()
    yield
    submissions.cache_clear()


@pytest.fixture
def guards_on(monkeypatch: pytest.MonkeyPatch) -> None:
    """Turn the guards on."""
    monkeypatch.setenv("CLINE_HOOKS_FRONTEND", "pi")


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, just_on_path: None) -> Path:
    """Return a git repo whose test command is `just`."""
    path = tmp_path / "repo"
    path.mkdir()
    (path / "justfile").write_text("default:\n", encoding="utf-8")
    (path / "a.txt").write_text("one", encoding="utf-8")
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    monkeypatch.delenv("PI_CONTEXT_TEST_CMD", raising=False)
    monkeypatch.delenv("PYTEST_ADDOPTS", raising=False)
    return path


@pytest.fixture
def hook(repo: Path) -> RunHook:
    """Return a function that sends a hook event to the guard from the repo."""

    def run(hook_name: str, **kwargs: object) -> HookResult | None:
        return CommitGuard().on_hook(
            hook_name, logger=LOGGER, workspace_roots=[str(repo)], **kwargs
        )

    return run


Tested = Callable[..., HookResult | None]


@pytest.fixture
def tested(hook: RunHook, repo: Path) -> Tested:
    """Return a function that commits every change and asks the guard whether a push line, `git push` by default, may run, which only the test gate decides in a repo without a remote."""

    def push(command: str = "git push") -> HookResult | None:
        git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t"]
        subprocess.run([*git, "add", "-A"], check=True)
        subprocess.run([*git, "commit", "-qm", "x", "--allow-empty"], check=True)
        return hook("PreShell", command=command)

    return push


def ran(
    hook: RunHook,
    command: str,
    success: bool = True,
    changes: Callable[[], object] = lambda: None,
    **extra: object,
) -> None:
    """Report a shell call starting, making the changes, then finishing."""
    hook("PreShell", command=command)
    changes()
    hook(
        "PostToolUse",
        tool_name="execute_command",
        parameters={"command": command},
        success=success,
        **extra,
    )


def _unstaged_names(repo: Path) -> set[str]:
    out = subprocess.run(
        ["git", "-C", str(repo), "diff", "--name-only"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return set(out.split())


def _with_remote(repo: Path) -> list[str]:
    """Commit the repo on `main`, point `origin/HEAD` and `origin/main` at it, create `pr` there, give `origin/pr` one commit beyond it, and return the git command for the repo."""
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run([*git, "commit", "-qm", "init"], check=True)
    subprocess.run([*git, "branch", "-M", "main"], check=True)
    subprocess.run([*git, "branch", "pr"], check=True)
    subprocess.run([*git, "update-ref", "refs/remotes/origin/main", "HEAD"], check=True)
    work = subprocess.run(
        [*git, "commit-tree", "HEAD^{tree}", "-p", "HEAD", "-m", "work"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    subprocess.run([*git, "update-ref", "refs/remotes/origin/pr", work], check=True)
    subprocess.run(
        [*git, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main"],
        check=True,
    )
    return git


def _reviewed(repo: Path, *receipts: str) -> None:
    """Run `llm-prompts review-receipt` in the repo for each receipt, both by default."""
    with contextlib.chdir(repo):
        for receipt in receipts or ("scope", "clean"):
            with patch("sys.argv", ["llm-prompts", "review-receipt", receipt]):
                assert run_capturing_exit(cli.main) is None


def _test_receipt(repo: Path, command: str) -> int | str | None:
    """Run `llm-prompts test-receipt --run <command>` in the repo and return its exit code."""
    with (
        contextlib.chdir(repo),
        patch("sys.argv", ["llm-prompts", "test-receipt", "--run", command]),
    ):
        return run_capturing_exit(cli.main)


@pytest.mark.real_io
@pytest.mark.usefixtures("guards_on")
class TestCommitGuard:
    def test_a_test_receipt_run_of_the_test_command_unlocks_a_push(
        self, tested: Tested, repo: Path
    ) -> None:
        assert tested() is not None
        assert _test_receipt(repo, "just") is None
        assert tested() is None
        (repo / "a.txt").write_text("two", encoding="utf-8")
        assert tested() is not None

    @pytest.mark.parametrize(
        ("body", "command", "env", "code"),
        [
            ("", "true", {}, None),
            ("    false\n", "just", {}, 1),
            ("    echo two > a.txt\n", "just", {}, 1),
            ("", "just", {"PI_CONTEXT_TEST_CMD": "just"}, None),
        ],
    )
    def test_a_test_receipt_run_that_is_not_a_clean_pass_of_the_test_command_leaves_a_push_blocked(
        self,
        tested: Tested,
        repo: Path,
        monkeypatch: pytest.MonkeyPatch,
        body: str,
        command: str,
        env: dict[str, str],
        code: int | None,
    ) -> None:
        (repo / "justfile").write_text(f"default:\n{body}", encoding="utf-8")
        for name, value in env.items():
            monkeypatch.setenv(name, value)
        assert _test_receipt(repo, command) == code
        monkeypatch.delenv("PI_CONTEXT_TEST_CMD", raising=False)
        assert tested() is not None

    def test_push_needs_a_test_run_on_the_same_files(
        self, tested: Tested, hook: RunHook, repo: Path
    ) -> None:
        blocked = tested()
        assert blocked is not None and "redirected to a file" in (blocked.block or "")

        ran(hook, "just")
        assert tested() is None

        (repo / "a.txt").write_text("two", encoding="utf-8")
        assert tested() is not None

    @pytest.mark.parametrize("command", ["just test", "just test -k one"])
    @pytest.mark.parametrize("push", ["git push", "gh pr create --draft"])
    def test_a_passing_narrower_run_of_the_runner_unlocks_a_submission(
        self, tested: Tested, hook: RunHook, command: str, push: str
    ) -> None:
        assert tested(push) is not None

        ran(hook, command, tool_result="3 passed in 0.1s")
        assert tested(push) is None

    @pytest.mark.parametrize(
        ("command", "output"),
        [
            ("just test -k nomatch", "no tests ran in 0.01s"),
            ("just test -k nomatch", "running 0 tests\n\ntest result: ok. 0 passed"),
            ("just test --collect-only", "5 tests collected in 0.01s"),
            ("just test -n", "pytest -k one"),
            ("just test --help", "usage: just"),
            ("just test -k nomatch", None),
        ],
    )
    def test_a_run_that_ran_no_tests_does_not_unlock_a_submission(
        self, tested: Tested, hook: RunHook, command: str, output: str | None
    ) -> None:
        ran(hook, command, tool_result=output)
        assert tested() is not None

    @pytest.mark.parametrize(
        ("log", "unlocks"),
        [("3 passed in 0.1s", True), ("0 passed", False), ("", False)],
    )
    def test_a_redirected_narrower_run_counts_by_the_output_in_its_file(
        self, tested: Tested, hook: RunHook, repo: Path, log: str, unlocks: bool
    ) -> None:
        (repo / "j.log").write_text(log, encoding="utf-8")
        ran(hook, "just test -k x > j.log 2>&1; echo rc=$?", tool_result="rc=0\n")
        assert (tested() is None) is unlocks

    @pytest.mark.parametrize(
        ("command", "success"),
        [
            ("npm test", True),
            ("just lint", True),
        ],
    )
    def test_a_run_that_is_not_a_passing_run_of_the_runner_does_not_unlock_a_submission(
        self, tested: Tested, hook: RunHook, command: str, success: bool
    ) -> None:
        ran(hook, command, success=success, tool_result="3 passed")
        assert tested() is not None

    @pytest.mark.parametrize(
        ("gate", "command", "output", "unlocks"),
        [
            ("uv run pytest", "uv run pytest tests/x.py -k y", "2 passed in 1s", True),
            ("uv run pytest", "pytest -q", "2 passed in 1s", False),
            (
                "uv run pytest",
                "uv run pytest --collect-only",
                "5 tests collected",
                False,
            ),
            ("uv run pytest", "uv run pytest --help", "usage: pytest", False),
            (
                "uv run pytest",
                "uv run pytest -k nomatch",
                "no tests ran in 0.1s",
                False,
            ),
            (
                "cargo test",
                "cargo test one",
                "test result: ok. 1 passed; 0 failed",
                True,
            ),
            ("cargo test", "cargo test --no-run", "Finished test profile", False),
            ("cargo test", "cargo test -- --list", "3 tests, 0 benchmarks", False),
            ("go test ./...", "go test -run One ./...", "ok  \tpkg\t0.3s", True),
            (
                "go test ./...",
                "go test -run No ./...",
                "ok  \tpkg\t0.1s [no tests to run]",
                False,
            ),
            ("go test ./...", "go test -list . ./...", "TestA\nok  \tpkg\t0.1s", False),
            ("npm test", "npm test -- -t one", "Tests:       1 passed, 1 total", True),
            ("npm test", "npm test -- --listTests", "/repo/a.test.js", False),
            (
                "npm test",
                "npm test -- --test-name-pattern one",
                "\u2139 tests 5\n\u2139 pass 5\n\u2139 fail 0",
                True,
            ),
            (
                "npm test",
                "npm test -- --test-name-pattern none",
                "\u2139 tests 0\n\u2139 pass 0\n\u2139 fail 0",
                False,
            ),
            ("./gradlew test", "./gradlew test --tests X", "BUILD SUCCESSFUL", True),
            ("./gradlew test", "./gradlew test --tests X", "FAILED", False),
            ("./gradlew test", "./gradlew test -m", "BUILD SUCCESSFUL", False),
            (
                "cargo test --workspace",
                "cargo test one",
                "test result: ok. 1 passed; 0 failed",
                True,
            ),
            (
                "./gradlew test --tests X",
                "./gradlew test --tests Y",
                "BUILD SUCCESSFUL",
                True,
            ),
        ],
    )
    def test_a_configured_command_counts_a_run_that_its_gate_shows_ran_tests(
        self,
        tested: Tested,
        hook: RunHook,
        monkeypatch: pytest.MonkeyPatch,
        gate: str,
        command: str,
        output: str,
        unlocks: bool,
    ) -> None:
        monkeypatch.setenv("PI_CONTEXT_TEST_CMD", gate)
        ran(hook, command, tool_result=output)
        assert (tested() is None) is unlocks

    @pytest.mark.parametrize("target", ["~/j.log", "$RUNLOG", "$TMPDIR/j.log"])
    def test_a_redirect_target_with_a_variable_or_home_is_expanded(
        self,
        tested: Tested,
        hook: RunHook,
        repo: Path,
        monkeypatch: pytest.MonkeyPatch,
        target: str,
    ) -> None:
        monkeypatch.setenv("HOME", str(repo))
        monkeypatch.setenv("TMPDIR", str(repo))
        monkeypatch.setenv("RUNLOG", str(repo / "j.log"))
        (repo / "j.log").write_text("3 passed in 0.1s", encoding="utf-8")
        ran(hook, f"just test -k x > {target} 2>&1; echo rc=$?", tool_result="rc=0\n")
        assert tested() is None

    def test_a_redirect_target_from_a_shell_variable_is_not_read(
        self, tested: Tested, hook: RunHook, repo: Path
    ) -> None:
        (repo / "j.log").write_text("3 passed in 0.1s", encoding="utf-8")
        ran(
            hook,
            "log=j.log; just test -k x > $log 2>&1; echo rc=$?",
            tool_result="rc=0\n",
        )
        assert tested() is not None

    def test_a_just_repo_counts_a_narrower_run_of_the_runner_of_another_gate(
        self, tested: Tested, hook: RunHook, repo: Path
    ) -> None:
        (repo / "pyproject.toml").write_text("[project]\n", encoding="utf-8")
        (repo / "uv.lock").write_text("", encoding="utf-8")
        (repo / "tests").mkdir()
        ran(hook, "uv run pytest tests/x.py -k y", tool_result="1 passed in 0.1s")
        assert tested() is None

    def test_a_chained_line_names_the_sub_command_that_was_blocked(
        self, tested: Tested, repo: Path
    ) -> None:
        blocked = tested("git status && git push origin HEAD")
        assert blocked is not None and "Blocked `git push origin HEAD`" in (
            blocked.block or ""
        )

    def test_a_mode_change_after_the_test_run_needs_a_new_run(
        self, tested: Tested, hook: RunHook, repo: Path
    ) -> None:
        ran(hook, "just")
        (repo / "a.txt").chmod(0o755)
        assert tested() is not None

        ran(hook, "just")
        (repo / "a.txt").unlink()
        (repo / "a.txt").symlink_to("justfile")
        assert tested() is not None

    def test_a_submodule_moved_after_the_test_run_needs_a_new_run(
        self, tested: Tested, hook: RunHook, repo: Path
    ) -> None:
        sub = repo / "sub"
        sub.mkdir()
        git = ["git", "-c", "user.name=t", "-c", "user.email=t@t"]
        subprocess.run(["git", "init", "-q", str(sub)], check=True)
        subprocess.run(
            [*git, "-C", str(sub), "commit", "-q", "--allow-empty", "-m", "one"],
            check=True,
        )
        subprocess.run(
            ["git", "-C", str(repo), "add", "sub"], check=True, capture_output=True
        )
        ran(hook, "just")
        assert tested() is None

        subprocess.run(
            [*git, "-C", str(sub), "commit", "-q", "--allow-empty", "-m", "two"],
            check=True,
        )
        assert tested() is not None

    def test_only_a_passing_run_of_the_test_command_by_itself_counts(
        self, tested: Tested, hook: RunHook, repo: Path
    ) -> None:
        ran(hook, "just", success=False)
        ran(hook, "just | cat")
        ran(hook, "just lint")
        hook(
            "PostToolUse",
            tool_name="execute_command",
            parameters={"command": "just", "action": "start"},
            success=True,
        )
        assert tested() is not None

        ran(hook, f"cd {repo} && timeout 600 just", parent_tool_call_id="outer")
        assert tested() is None

    def test_a_just_run_with_a_uv_run_override_counts(
        self, tested: Tested, hook: RunHook, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        ran(hook, "just --set uv_run 'uv run' lint")
        ran(hook, "just --set uv_run")
        ran(hook, "just --set uv_run true")
        ran(hook, "just --set uv_run 'uv run true'")
        ran(hook, "just --set uv_run 'uv run --help'")
        ran(hook, "just --set uv_run 'uv run -q;#'")
        ran(hook, "just --set other x")
        ran(hook, "just --set uv_run 'uv run' --set other x")
        assert tested() is not None

        monkeypatch.setenv("PI_CONTEXT_TEST_CMD", "just test")
        ran(hook, "just --set uv_run 'uv run' test")
        assert tested() is not None

        monkeypatch.delenv("PI_CONTEXT_TEST_CMD")
        ran(hook, "just --set uv_run 'uv run --frozen' > j.log 2>&1")
        assert tested() is None

    def test_a_uv_run_of_the_just_gate_counts(
        self, tested: Tested, hook: RunHook
    ) -> None:
        ran(hook, "uv run just lint")
        ran(hook, "uv run --help just")
        assert tested() is not None

        ran(hook, "uv run --frozen just > j.log 2>&1")
        assert tested() is None

    def test_a_locked_uv_run_of_the_test_command_counts(
        self, tested: Tested, hook: RunHook, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("PI_CONTEXT_TEST_CMD", "uv run pytest")
        ran(hook, "uv run --locked --help pytest")
        assert tested() is not None

        ran(hook, "uv run --locked --no-sync pytest")
        assert tested() is None

    def test_a_test_run_in_a_line_that_does_not_parse_says_it_was_not_counted(
        self, tested: Tested, hook: RunHook, repo: Path
    ) -> None:
        noted = hook(
            "PostToolUse",
            tool_name="execute_command",
            parameters={"command": f"cd {repo} && python3 - <<'EOF'\nx\nEOF\njust\n("},
            success=True,
        )
        assert noted is not None and noted.notes == [
            "The test run was not counted: the shell line did not parse (for example, an unclosed parenthesis). Run the test command alone."
        ]
        blocked = tested()
        assert blocked is not None and blocked.block is not None
        assert "did not parse" in blocked.block

        ran(hook, "just")
        assert tested() is None

    @pytest.mark.parametrize(
        ("line", "reason"),
        [("just | tail", "piped"), ("just; echo rc=$?", "not redirected to a file")],
    )
    def test_the_push_block_names_the_uncounted_test_call(
        self, tested: Tested, hook: RunHook, line: str, reason: str
    ) -> None:
        ran(hook, line)
        blocked = tested()
        assert blocked is not None and blocked.block is not None
        assert f"`{line}` did not count: it was {reason}" in blocked.block

    def test_a_push_beside_a_running_test_call_does_not_cite_an_older_piped_call(
        self, tested: Tested, hook: RunHook
    ) -> None:
        ran(hook, "just | tail")
        hook("PreShell", command="just")
        blocked = tested()
        assert blocked is not None and blocked.block is not None
        assert "did not count" not in blocked.block
        assert "still running" in blocked.block

    def test_a_failed_test_call_is_not_reported_as_still_running(
        self, tested: Tested, hook: RunHook
    ) -> None:
        ran(hook, "just", success=False)
        blocked = tested()
        assert blocked is not None and blocked.block is not None
        assert "still running" not in blocked.block

    def test_a_different_recipe_running_is_not_a_running_test_call(
        self, tested: Tested, hook: RunHook
    ) -> None:
        hook("PreShell", command="just lint")
        blocked = tested()
        assert blocked is not None and blocked.block is not None
        assert "still running" not in blocked.block

    def test_a_test_call_with_no_finish_event_stops_counting_as_running(
        self, tested: Tested, hook: RunHook
    ) -> None:
        hook("PreShell", command="just")
        with patch.object(uncounted, "_clock", return_value=time.time() + 3600):
            blocked = tested()
        assert blocked is not None and blocked.block is not None
        assert "still running" not in blocked.block

    def test_an_uncounted_call_keeps_the_mark_of_a_concurrent_real_run(
        self, tested: Tested, hook: RunHook
    ) -> None:
        hook("PreShell", command="just")
        ran(hook, "just | tail")
        hook(
            "PostToolUse",
            tool_name="execute_command",
            parameters={"command": "just"},
            success=True,
        )
        assert tested() is None

    @pytest.mark.parametrize(
        ("line", "reason"),
        [
            ("just | tail", "piped"),
            ("just lint-check", "not a test recipe"),
            ("just test; echo rc=$?", "not redirected to a file"),
            ("just test; ls", "chained with other steps"),
            ("just ci > /tmp/l 2>&1; echo rc=$?", "not a test recipe"),
            ("just ci > /tmp/l 2>&1; ls; echo rc=$?", "chained with other steps"),
        ],
    )
    def test_the_push_block_names_the_cause_behind_a_cd_prefix(
        self, tested: Tested, hook: RunHook, repo: Path, line: str, reason: str
    ) -> None:
        full = f"cd {repo} && {line}"
        ran(hook, full)
        blocked = tested()
        assert blocked is not None and blocked.block is not None
        assert f"`{full}` did not count: it was {reason}" in blocked.block

    def test_a_test_run_after_a_quoted_heredoc_counts(
        self, tested: Tested, hook: RunHook, repo: Path
    ) -> None:
        ran(hook, f"cd {repo} && python3 - <<'EOF'\nx\nEOF\njust")
        assert tested() is None

    @pytest.mark.parametrize(
        ("before", "after"),
        [
            ("echo \"<<'EOF'\"", ""),
            ("true # <<'EOF'", ""),
            ("cat <<<'EOF'", ""),
            ("cat <<'EOF' \"a\n\"\nx\nEOF", 'echo "\n'),
            ("cat <<'E'OF\nx\nEOF", "E\n"),
            ("cat <<-'E'OF\nx\nEOF", "E\n"),
            ('cat <<\\E"OF"\nx\nEOF', "E\n"),
            ("git add a.txt && git commit -F - <<'E'OF\nx\nEOF", "E\n"),
        ],
    )
    def test_a_quoted_delimiter_outside_a_heredoc_hides_no_command(
        self, tested: Tested, before: str, after: str
    ) -> None:
        line = f"{before}\ngit push\n{after}EOF"
        assert commit_guard._parse(line) is None or tested(line) is not None
        assert commit_guard._parse(f"{line}\ncat <<'X'\ny\nX") is None

    @pytest.mark.parametrize("after", ["", "\ncat <<'X'\ny\nX"])
    def test_a_line_that_breaks_the_shell_tokenizer_does_not_parse(
        self, after: str
    ) -> None:
        assert commit_guard._parse(f'git push "$(cat <<-EOF\n)"{after}') is None

    @pytest.mark.parametrize(
        ("gate", "command"),
        [
            ("", "cat <<'EOF' > notes.md\nrun just\nEOF\n("),
            ("", "cat <<'EOF' > notes.md\n\tEOF\nrun just\nEOF\n("),
            ("uv run pytest", "uv run python - <<'EOF'\nx\nEOF\n("),
        ],
    )
    def test_an_unparsed_line_without_the_test_command_outside_a_heredoc_gets_no_note(
        self,
        tested: Tested,
        hook: RunHook,
        monkeypatch: pytest.MonkeyPatch,
        gate: str,
        command: str,
    ) -> None:
        if gate:
            monkeypatch.setenv("PI_CONTEXT_TEST_CMD", gate)
        noted = hook(
            "PostToolUse",
            tool_name="execute_command",
            parameters={"command": command},
            success=True,
        )
        assert noted is None
        blocked = tested()
        assert blocked is not None and blocked.block is not None
        assert "did not parse" not in blocked.block

    @pytest.mark.parametrize("command", ["just > /tmp/j.log", "just > j.log 2>&1"])
    def test_a_redirected_run_counts_only_when_it_passes_alone(
        self, tested: Tested, hook: RunHook, command: str
    ) -> None:
        ran(hook, command, success=False)
        ran(hook, f"{command}; echo rc=$?")
        ran(hook, f"{command}; echo rc=$?", tool_result="rc=1\n")
        ran(hook, f"{command}; echo rc=$? > out", tool_result="")
        ran(hook, f"{command}; echo rc=$?; echo rc=0", tool_result="rc=1\nrc=0\n")
        ran(hook, f"{command}; echo rc=$?", tool_result="rc=0\nrc=1\n")
        ran(hook, f"cat old.log && {command}; echo rc=$?", tool_result="rc=0\nrc=1\n")
        ran(hook, f"cat old.log && {command}; echo rc=$?", tool_result="rc=0\n")
        ran(hook, f"true || {command}; echo rc=$?", tool_result="rc=0\n")
        ran(hook, f"echo 'a;b' && {command}; echo rc=$?", tool_result="rc=0\n")
        ran(hook, f"! {command}; echo rc=$?", tool_result="rc=0\n")
        ran(hook, "just; echo exit=$?", tool_result="exit=0\n")
        assert tested() is not None

        ran(hook, f"{command} && echo ok")
        assert tested() is None

    @pytest.mark.parametrize(
        ("before", "name"),
        [("cd . && ", "rc"), ("cd . && ", "exit"), ("cd . && true; ", "rc")],
    )
    def test_a_redirected_run_counts_when_its_echoed_exit_code_is_zero(
        self, tested: Tested, hook: RunHook, before: str, name: str
    ) -> None:
        ran(
            hook,
            f"{before}just > j.log 2>&1; echo {name}=$?",
            tool_result=f"{name}=0\n\n[output truncated]\n",
        )
        assert tested() is None

    def test_a_run_chained_before_a_command_that_may_change_files_does_not_count(
        self, tested: Tested, hook: RunHook, repo: Path
    ) -> None:
        ran(hook, "just && rm a.txt")
        assert tested() is not None
        ran(hook, "just && echo x > a.txt")
        ran(hook, "just && echo x >> a.txt")
        assert tested() is not None

        ran(hook, "just && echo done > /dev/null")
        assert tested() is None

    @pytest.mark.parametrize(
        ("command", "tool_result"),
        [("cd . && just", None), ("just > j.log 2>&1; echo rc=$?", "rc=0\n")],
    )
    def test_a_commit_stages_the_fixes_of_a_run(
        self, hook: RunHook, repo: Path, command: str, tool_result: str | None
    ) -> None:
        (repo / "a.txt").write_text("edited", encoding="utf-8")
        subprocess.run(["git", "-C", str(repo), "add", "a.txt"], check=True)
        (repo / "a.txt").write_text("edited again", encoding="utf-8")
        ran(hook, "just")
        assert hook("PreShell", command="git commit -m x") is None

        subprocess.run(["git", "-C", str(repo), "add", "a.txt"], check=True)
        ran(
            hook,
            command,
            changes=lambda: (repo / "a.txt").write_text("fixed", encoding="utf-8"),
            tool_result=tool_result,
        )
        assert hook("PreShell", command="git commit -m x") is None
        assert _unstaged_names(repo) == set()
        ran(hook, "timeout 600 just")
        assert hook("PreShell", command="git commit -m x") is None

    def test_a_commit_stages_only_the_fixes_still_unstaged(
        self, hook: RunHook, repo: Path
    ) -> None:
        def fix_files() -> None:
            for name in ("a.txt", "b.txt", "c.txt"):
                (repo / name).write_text("fixed", encoding="utf-8")

        for name in ("b.txt", "c.txt"):
            (repo / name).write_text("one", encoding="utf-8")
        git = ["git", "-C", str(repo)]
        subprocess.run([*git, "add", "-A"], check=True)
        ran(hook, "just", changes=fix_files)
        subprocess.run([*git, "add", "a.txt"], check=True)
        subprocess.run([*git, "checkout", "--", "b.txt"], check=True)
        assert hook("PreShell", command="git commit -m x") is None
        assert _unstaged_names(repo) == set()

    @pytest.mark.parametrize(
        "command",
        [
            "git add a.txt && git commit -m x",
            "git add a.txt && git commit -m x && git -P log --oneline -2 | cat",
            'git add a.txt && git commit -m "$(cat <<EOF\nfix: x\nEOF\n)"',
            'git add a.txt && git commit -m "$(cat <<-EOF\n\tfix: x\n\tEOF\n)"',
            *(
                f'git add a.txt && git commit -m "$(cat <<{quoted}\nfix: x\nEOF\n)"'
                for quoted in ["'EOF'", "-'EOF'", '-"EOF"', "-\\EOF"]
            ),
            "git add a.txt && git commit -F - <<'EOF'\nfix: $(git reset a.txt)\nEOF",
            "git commit -am x",
            "git commit --all -m x",
        ],
    )
    def test_a_commit_counts_the_fixes_its_line_stages(
        self, hook: RunHook, repo: Path, command: str
    ) -> None:
        subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
        ran(
            hook,
            "just",
            changes=lambda: (repo / "a.txt").write_text("fixed", encoding="utf-8"),
        )
        assert hook("PreShell", command=command) is None

    def test_a_commit_skips_files_a_run_only_touched(
        self, hook: RunHook, repo: Path
    ) -> None:
        def touch_justfile_and_fix_a() -> None:
            os.utime(repo / "justfile", (0, 0))
            (repo / "a.txt").write_text("fixed", encoding="utf-8")
            (repo / "run.sh").chmod(0o755)

        (repo / "run.sh").write_text("", encoding="utf-8")
        subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
        ran(hook, "just", changes=touch_justfile_and_fix_a)
        assert hook("PreShell", command="git commit -m x") is None
        assert _unstaged_names(repo) == set()

    def test_a_commit_stages_a_fix_that_only_changed_the_mode(
        self, hook: RunHook, repo: Path
    ) -> None:
        (repo / "run.sh").write_text("", encoding="utf-8")
        subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
        (repo / "run.sh").write_text("edited", encoding="utf-8")
        ran(hook, "just", changes=lambda: (repo / "run.sh").chmod(0o755))
        assert hook("PreShell", command="git commit -m x") is None
        assert _unstaged_names(repo) == set()

    def test_a_run_and_commit_after_cd_count_in_the_cd_directory(
        self, repo: Path, tmp_path: Path
    ) -> None:
        def elsewhere(hook_name: str, **kwargs: object) -> HookResult | None:
            return CommitGuard().on_hook(
                hook_name, logger=LOGGER, workspace_roots=[str(tmp_path)], **kwargs
            )

        subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
        ran(
            elsewhere,
            f"cd {repo} && just",
            changes=lambda: (repo / "a.txt").write_text("fixed", encoding="utf-8"),
        )
        assert (
            elsewhere(
                "PreShell", command=f"cd {repo} && git add a.txt && git commit -m x"
            )
            is None
        )

    def test_a_commit_stages_the_fixes_of_a_run_to_a_file_with_a_non_utf8_name(
        self, hook: RunHook, repo: Path
    ) -> None:
        name = os.fsdecode(b"caf\xe9.txt")
        try:
            (repo / name).write_text("one", encoding="utf-8")
        except (OSError, UnicodeEncodeError):
            pytest.skip("the file system cannot name a file with non-UTF-8 bytes")
        subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
        ran(
            hook,
            "just",
            changes=lambda: (repo / name).write_text("fixed", encoding="utf-8"),
        )
        assert hook("PreShell", command="git commit -m x") is None
        assert _unstaged_names(repo) == set()

    def test_a_line_without_a_test_run_leaves_the_gate_undetected(
        self, hook: RunHook, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def detect(toplevel: Path) -> None:
            raise AssertionError(toplevel)

        monkeypatch.setattr(commit_guard, "_test_gate", detect)
        assert (
            hook("PreShell", command="cd . && ls && cat x && wc -l y && rg z") is None
        )

    def test_a_run_whose_start_was_not_seen_does_not_count(
        self, tested: Tested, hook: RunHook
    ) -> None:
        hook(
            "PostToolUse",
            tool_name="execute_command",
            parameters={"command": "just"},
            success=True,
        )
        blocked = tested()
        assert blocked is not None and "did not see it start" in (blocked.block or "")

    def test_a_redirected_or_chained_run_counts_when_its_result_decides_the_call(
        self, tested: Tested, hook: RunHook
    ) -> None:
        ran(hook, "just; ls")
        ran(hook, "just || true")
        assert tested() is not None

        ran(hook, "ls -la; just > /tmp/just.log 2>&1")
        assert tested() is None

    @pytest.mark.parametrize(
        ("files", "command"),
        [
            ({"package.json": '{"scripts": {"test": "vitest"}}'}, "npm test"),
            (
                {"package.json": '{"scripts": {"test": "x"}}', "yarn.lock": ""},
                "yarn test",
            ),
            (
                {"package.json": '{"scripts": {"test": "x"}}', "bun.lock": ""},
                "bun run test",
            ),
            (
                {"package.json": '{"scripts": {"test": "x"}}', "bun.lockb": ""},
                "bun run test",
            ),
            ({"Makefile": "build:\n\ttrue\ntest:\n\ttrue\n"}, "make test"),
            ({"Cargo.toml": ""}, "cargo test"),
            ({"go.mod": ""}, "go test ./..."),
            ({"pytest.ini": ""}, "pytest"),
            ({"pyproject.toml": "[tool.pytest.ini_options]\n"}, "pytest"),
        ],
    )
    def test_the_gate_is_detected_from_the_repo_files(
        self,
        tested: Tested,
        hook: RunHook,
        repo: Path,
        monkeypatch: pytest.MonkeyPatch,
        files: dict[str, str],
        command: str,
    ) -> None:
        monkeypatch.setattr(shutil, "which", lambda name: f"/bin/{name}")
        (repo / "justfile").unlink()
        for name, text in files.items():
            (repo / name).write_text(text, encoding="utf-8")
        assert tested() is not None

        ran(hook, f"{command} && echo done")
        assert tested() is None

    def test_a_gradle_wrapper_run_satisfies_the_gradlew_gate(
        self, tested: Tested, hook: RunHook, repo: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        which = shutil.which
        monkeypatch.setattr(
            shutil, "which", lambda name: which(name) if "/" in name else None
        )
        (repo / "justfile").unlink()
        (repo / "gradlew").write_text("", encoding="utf-8")
        (repo / "gradlew").chmod(0o755)
        blocked = tested()
        assert blocked is not None and "`./gradlew test`" in (blocked.block or "")

        ran(hook, "./gradlew test && echo done")
        assert tested() is None

    def test_a_gate_whose_path_program_is_not_executable_is_skipped(
        self, tested: Tested, hook: RunHook, repo: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        which = shutil.which
        monkeypatch.setattr(
            shutil, "which", lambda name: which(name) if "/" in name else None
        )
        (repo / "justfile").unlink()
        (repo / "gradlew").write_text("", encoding="utf-8")
        assert tested() is None

    @pytest.mark.parametrize(
        "command", ["/usr/bin/just", "/usr/bin/timeout 600 just", ".venv/bin/just"]
    )
    def test_a_run_typed_with_a_path_still_satisfies_the_gate(
        self, tested: Tested, hook: RunHook, command: str
    ) -> None:
        ran(hook, command)
        assert tested() is None

    def test_a_gate_whose_tool_is_missing_gives_way_to_the_next(
        self, tested: Tested, hook: RunHook, repo: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            shutil, "which", lambda name: None if name == "just" else f"/bin/{name}"
        )
        (repo / "package.json").write_text(
            '{"scripts": {"test": "x"}}', encoding="utf-8"
        )
        blocked = tested()
        assert blocked is not None and "`npm test`" in (blocked.block or "")

    def test_a_repo_whose_only_gate_tool_is_missing_has_no_gate(
        self, tested: Tested, hook: RunHook, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(shutil, "which", lambda name: None)
        assert tested() is None

    @pytest.mark.parametrize(
        "makefile", ["build:\n\ttrue\n", "test := x\n", "test = x\n", "test ::= x\n"]
    )
    def test_a_makefile_without_a_test_target_picks_no_make_gate(
        self,
        tested: Tested,
        hook: RunHook,
        repo: Path,
        monkeypatch: pytest.MonkeyPatch,
        makefile: str,
    ) -> None:
        monkeypatch.setattr(shutil, "which", lambda name: f"/bin/{name}")
        (repo / "justfile").unlink()
        (repo / "Makefile").write_text(makefile, encoding="utf-8")
        assert tested() is None

    def test_a_passing_gate_counts_whatever_its_output_shows(
        self, tested: Tested, hook: RunHook, repo: Path
    ) -> None:
        (repo / "justfile").unlink()
        (repo / "package.json").write_text(
            '{"scripts": {"test": "jest"}}', encoding="utf-8"
        )
        ran(
            hook,
            "npm test",
            result="[capped: 51291 chars, ref rc-1; result_fetch({ref})]",
        )
        assert tested() is None

    def test_a_test_run_on_files_that_already_passed_is_skipped(
        self, hook: RunHook, repo: Path
    ) -> None:
        assert hook("PreShell", command="just") is None

        ran(hook, "just")
        skipped = hook("PreShell", command="timeout 600 just")
        assert skipped is not None and skipped.updated_input is not None
        assert skipped.updated_input["command"].startswith("echo ")
        assert skipped.fallback_notes

        (repo / "a.txt").write_text("two", encoding="utf-8")
        assert hook("PreShell", command="just") is None

    def test_only_a_test_run_by_itself_is_skipped(
        self, hook: RunHook, repo: Path
    ) -> None:
        ran(hook, "just")
        assert hook("PreShell", command="just lint") is None
        assert hook("PreShell", command="just && git commit -m x") is None

    @pytest.fixture
    def fake_uv(
        self, repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> Path:
        """Put a `uv` on the PATH whose `--version` output is the content of the returned file, and add a uv.lock."""
        (repo / "uv.lock").write_text("lock", encoding="utf-8")
        tool = tmp_path / "bin" / "uv"
        tool.parent.mkdir()
        version = tool.with_name("uv.version")
        version.write_text("1", encoding="utf-8")
        tool.write_text(f'#!/bin/sh\ncat "{version}"\n', encoding="utf-8")
        tool.chmod(0o755)
        monkeypatch.setenv("PATH", f"{tool.parent}:{os.environ['PATH']}")
        return version

    def test_a_new_lockfile_tool_version_needs_a_new_run(
        self, tested: Tested, hook: RunHook, fake_uv: Path
    ) -> None:
        ran(hook, "just")
        assert hook("PreShell", command="just") is not None

        fake_uv.write_text("2", encoding="utf-8")
        assert hook("PreShell", command="just") is None
        assert tested() is None

    @pytest.mark.parametrize("probe", ["exit 1", "sleep 30"])
    def test_a_failed_tool_probe_never_skips_a_run_nor_delays_a_push(
        self,
        tested: Tested,
        hook: RunHook,
        fake_uv: Path,
        monkeypatch: pytest.MonkeyPatch,
        probe: str,
    ) -> None:
        monkeypatch.setattr("llm_prompts.guards.receipts.PROBE_TIMEOUT_SECONDS", 0.1)
        ran(hook, "just")
        fake_uv.with_name("uv").write_text(f"#!/bin/sh\n{probe}\n", encoding="utf-8")
        assert hook("PreShell", command="just") is None
        ran(hook, "just")
        assert hook("PreShell", command="just") is None
        assert tested() is None

    def test_a_run_in_another_directory_is_not_skipped(
        self, tested: Tested, hook: RunHook, repo: Path
    ) -> None:
        sub = repo / "sub"
        sub.mkdir()

        def at(directory: Path, hook_name: str, **kwargs: object) -> HookResult | None:
            return CommitGuard().on_hook(
                hook_name, logger=LOGGER, workspace_roots=[str(directory)], **kwargs
            )

        at(sub, "PreShell", command="just")
        at(
            sub,
            "PostToolUse",
            tool_name="execute_command",
            parameters={"command": "just"},
            success=True,
        )
        assert at(sub, "PreShell", command="just") is not None
        assert at(repo, "PreShell", command="just") is None
        assert tested() is None

    def test_a_run_with_other_arguments_is_not_skipped(
        self, hook: RunHook, repo: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("PI_CONTEXT_TEST_CMD", "uv run pytest tests/unit")
        ran(hook, "uv run pytest tests/unit")
        assert hook("PreShell", command="uv run pytest tests/unit") is not None
        monkeypatch.setenv("PI_CONTEXT_TEST_CMD", "uv run pytest tests/integration")
        assert hook("PreShell", command="uv run pytest tests/integration") is None

    def test_push_also_needs_a_clean_tree(self, hook: RunHook, repo: Path) -> None:
        git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t"]
        subprocess.run([*git, "add", "-A"], check=True)
        subprocess.run([*git, "commit", "-qm", "init"], check=True)
        ran(hook, "just")
        assert hook("PreShell", command="git push") is None

        (repo / "new.txt").write_text("x", encoding="utf-8")
        ran(hook, "just")
        blocked = hook("PreShell", command="git push")
        assert blocked is not None and "commit" in (blocked.block or "")

    @pytest.mark.parametrize(
        "marker",
        [
            "rebase-merge",
            "rebase-apply",
            "MERGE_HEAD",
            "CHERRY_PICK_HEAD",
            "REVERT_HEAD",
            "BISECT_LOG",
        ],
    )
    def test_push_of_head_is_blocked_while_an_operation_is_in_progress(
        self, hook: RunHook, repo: Path, marker: str
    ) -> None:
        (repo / "justfile").unlink()
        git = _with_remote(repo)
        subprocess.run([*git, "tag", "v1.0"], check=True)
        (repo / ".git" / marker).mkdir()
        for command in ("git push --force-with-lease origin HEAD:pr", "git push"):
            blocked = hook("PreShell", command=command)
            assert blocked is not None and "in progress" in (blocked.block or "")
        for command in (
            "git push origin --delete old",
            "git push origin :old",
            "git push origin v1.0",
            "git push --tags",
            "git commit -m x",
            "git commit -m push",
        ):
            assert hook("PreShell", command=command) is None

    def test_an_operation_in_another_worktree_leaves_the_push_unblocked(
        self, repo: Path
    ) -> None:
        (repo / "justfile").unlink()
        git = _with_remote(repo)
        other = repo.parent / "other"
        subprocess.run(
            [*git, "worktree", "add", "-q", str(other), "-b", "w"], check=True
        )
        (repo / ".git" / "rebase-merge").mkdir()

        def push() -> HookResult | None:
            return CommitGuard().on_hook(
                "PreShell",
                logger=LOGGER,
                workspace_roots=[str(other)],
                command="git push origin HEAD:new",
            )

        assert push() is None
        (repo / ".git" / "worktrees" / "other" / "rebase-merge").mkdir()
        assert push() is not None

    @pytest.mark.parametrize(
        ("checkout", "command"),
        [
            ("pr", "git push --force-with-lease origin HEAD:pr"),
            ("pr", "git push"),
            ("pr", "git -C {repo} push -u origin pr"),
            ("main", "git push origin HEAD:pr"),
            ("main", "git push origin +main:refs/heads/pr"),
            ("--detach", "git push origin HEAD:refs/heads/pr"),
        ],
    )
    def test_push_that_would_empty_a_remote_branch_is_blocked(
        self, hook: RunHook, repo: Path, checkout: str, command: str
    ) -> None:
        (repo / "justfile").unlink()
        git = _with_remote(repo)
        subprocess.run([*git, "checkout", "-q", checkout], check=True)
        blocked = hook("PreShell", command=command.format(repo=repo))
        assert blocked is not None and "no commits beyond" in (blocked.block or "")
        assert hook("PreShell", command=command.format(repo=repo)) is None
        assert hook("PreShell", command=command.format(repo=repo)) is not None

    def test_push_with_no_remote_checks_the_branch_remote(
        self, hook: RunHook, repo: Path
    ) -> None:
        (repo / "justfile").unlink()
        git = _with_remote(repo)
        subprocess.run([*git, "checkout", "-q", "pr"], check=True)
        subprocess.run(
            [*git, "update-ref", "refs/remotes/fork/pr", "refs/remotes/origin/pr"],
            check=True,
        )
        subprocess.run(
            [*git, "update-ref", "refs/remotes/origin/pr", "HEAD"], check=True
        )
        subprocess.run([*git, "config", "branch.pr.remote", "fork"], check=True)
        blocked = hook("PreShell", command="git push")
        assert blocked is not None and "fork/pr" in (blocked.block or "")

    def test_push_that_leaves_a_remote_branch_its_commits_is_allowed(
        self, hook: RunHook, repo: Path
    ) -> None:
        (repo / "justfile").unlink()
        git = _with_remote(repo)
        subprocess.run([*git, "tag", "v1.0"], check=True)
        subprocess.run([*git, "checkout", "-q", "--detach"], check=True)
        subprocess.run(
            [*git, "update-ref", "refs/remotes/origin/staging", "HEAD"], check=True
        )
        for command in (
            "git push origin HEAD:staging",
            "git push origin v1.0",
            "git push --tags",
            "git push origin HEAD:refs/heads/new",
            "git push origin main",
            "git push origin --delete pr",
            "git push origin :pr",
        ):
            assert hook("PreShell", command=command) is None

        subprocess.run([*git, "checkout", "-q", "pr"], check=True)
        (repo / "a.txt").write_text("two", encoding="utf-8")
        subprocess.run([*git, "commit", "-qam", "work"], check=True)
        _reviewed(repo)
        assert hook("PreShell", command="git push") is None
        assert hook("PreShell", command="git push origin origin/main:pr") is not None

        subprocess.run(
            [*git, "symbolic-ref", "-d", "refs/remotes/origin/HEAD"], check=True
        )
        assert hook("PreShell", command="git push origin origin/main:pr") is None

    def test_push_of_a_fixup_commit_is_blocked_until_it_is_folded(
        self, hook: RunHook, repo: Path
    ) -> None:
        (repo / "justfile").unlink()
        git = _with_remote(repo)
        subprocess.run([*git, "checkout", "-q", "pr"], check=True)
        (repo / "a.txt").write_text("two", encoding="utf-8")
        subprocess.run([*git, "commit", "-qam", "fixup! work"], check=True)
        _reviewed(repo)
        blocked = hook("PreShell", command="git push --force-with-lease origin pr")
        assert blocked is not None and "fixup! work" in (blocked.block or "")
        subprocess.run([*git, "commit", "-q", "--amend", "-m", "work"], check=True)
        assert hook("PreShell", command="git push --force-with-lease origin pr") is None

    def test_force_push_of_a_branch_only_a_rebase_changed_is_blocked(
        self, hook: RunHook, repo: Path
    ) -> None:
        (repo / "justfile").unlink()
        git = _with_remote(repo)
        subprocess.run([*git, "checkout", "-q", "pr"], check=True)
        (repo / "a.txt").write_text("two", encoding="utf-8")
        subprocess.run([*git, "commit", "-qam", "work"], check=True)
        subprocess.run(
            [*git, "update-ref", "refs/remotes/origin/pr", "HEAD"], check=True
        )
        subprocess.run([*git, "checkout", "-q", "main"], check=True)
        (repo / "b.txt").write_text("up", encoding="utf-8")
        subprocess.run([*git, "add", "b.txt"], check=True)
        subprocess.run([*git, "commit", "-qm", "upstream"], check=True)
        subprocess.run(
            [*git, "update-ref", "refs/remotes/origin/main", "HEAD"], check=True
        )
        subprocess.run([*git, "checkout", "-q", "pr"], check=True)
        subprocess.run([*git, "rebase", "-q", "main"], check=True)
        _reviewed(repo)
        command = "git push --force-with-lease origin pr"
        blocked = hook("PreShell", command=command)
        assert blocked is not None and "only a rebase" in (blocked.block or "")
        assert "same batch" in (blocked.block or "")
        assert "push alone" in (blocked.block or "")

        (repo / "a.txt").write_text("three", encoding="utf-8")
        subprocess.run([*git, "commit", "-qam", "fix"], check=True)
        _reviewed(repo)
        assert hook("PreShell", command=command) is None

    def test_force_push_of_a_rebase_that_fixed_a_conflict_is_allowed(
        self, hook: RunHook, repo: Path
    ) -> None:
        (repo / "justfile").unlink()
        git = _with_remote(repo)
        subprocess.run([*git, "checkout", "-q", "main"], check=True)
        (repo / "c.txt").write_text("1\n2\n3\n", encoding="utf-8")
        subprocess.run([*git, "add", "c.txt"], check=True)
        subprocess.run([*git, "commit", "-qm", "lines"], check=True)
        subprocess.run([*git, "checkout", "-q", "-B", "pr"], check=True)
        (repo / "c.txt").write_text("1\nX\n3\n", encoding="utf-8")
        subprocess.run([*git, "commit", "-qam", "work"], check=True)
        subprocess.run(
            [*git, "update-ref", "refs/remotes/origin/pr", "HEAD"], check=True
        )
        subprocess.run([*git, "checkout", "-q", "main"], check=True)
        (repo / "c.txt").write_text("U\n2\n3\n", encoding="utf-8")
        subprocess.run([*git, "commit", "-qam", "upstream"], check=True)
        subprocess.run(
            [*git, "update-ref", "refs/remotes/origin/main", "HEAD"], check=True
        )
        subprocess.run([*git, "checkout", "-q", "pr"], check=True)
        rebase = subprocess.run(
            [*git, "rebase", "-q", "main"], capture_output=True, check=False
        )
        assert rebase.returncode != 0
        (repo / "c.txt").write_text("U\nX\n3\n", encoding="utf-8")
        subprocess.run([*git, "add", "c.txt"], check=True)
        subprocess.run(
            [*git, "-c", "core.editor=true", "rebase", "--continue"], check=True
        )
        _reviewed(repo)
        assert hook("PreShell", command="git push --force-with-lease origin pr") is None

    def test_a_pr_push_needs_both_review_receipts_for_its_diff(
        self, hook: RunHook, repo: Path
    ) -> None:
        (repo / "justfile").unlink()
        git = _with_remote(repo)
        subprocess.run([*git, "checkout", "-q", "pr"], check=True)
        (repo / "a.txt").write_text("two", encoding="utf-8")
        subprocess.run([*git, "commit", "-qam", "work"], check=True)
        for command in ("git push", "gh pr create --draft --fill"):
            blocked = hook("PreShell", command=command)
            assert all(
                part in str(blocked and blocked.block)
                for part in (
                    f"run {command[:12]} in a later call",
                    "inside the checkout",
                )
            )
        _reviewed(repo, "clean")
        assert hook("PreShell", command="git push") is not None

        _reviewed(repo, "scope")
        assert hook("PreShell", command="git push") is None
        assert hook("PreShell", command="gh pr create --draft --fill") is None
        assert hook("PreShell", command="git push origin main") is None

        (repo / "a.txt").write_text("three", encoding="utf-8")
        subprocess.run([*git, "commit", "-qam", "fix"], check=True)
        assert hook("PreShell", command="git push") is not None
        _reviewed(repo, "scope")
        assert hook("PreShell", command="git push") is not None
        _reviewed(repo, "clean")
        assert hook("PreShell", command="git push") is None

    def test_findings_on_a_diff_refuse_a_clean_receipt_and_block_a_push(
        self, hook: RunHook, repo: Path
    ) -> None:
        (repo / "justfile").unlink()
        git = _with_remote(repo)
        subprocess.run([*git, "checkout", "-q", "pr"], check=True)
        (repo / "a.txt").write_text("two", encoding="utf-8")
        subprocess.run([*git, "commit", "-qam", "work"], check=True)
        _reviewed(repo, "scope", "findings")
        with (
            contextlib.chdir(repo),
            patch("sys.argv", ["llm-prompts", "review-receipt", "clean"]),
        ):
            assert run_capturing_exit(cli.main) == 2
        assert hook("PreShell", command="git push") is not None
        _reviewed(repo, "declined")
        assert hook("PreShell", command="git push") is None

        (repo / "a.txt").write_text("three", encoding="utf-8")
        subprocess.run([*git, "commit", "-qam", "fix"], check=True)
        _reviewed(repo)
        assert hook("PreShell", command="git push") is None

    def test_review_receipts_from_a_subdirectory_count_for_the_repo(
        self, hook: RunHook, repo: Path
    ) -> None:
        (repo / "justfile").unlink()
        git = _with_remote(repo)
        subprocess.run([*git, "checkout", "-q", "pr"], check=True)
        (repo / "sub").mkdir()
        (repo / "sub" / "b.txt").write_text("two", encoding="utf-8")
        subprocess.run([*git, "add", "-A"], check=True)
        subprocess.run([*git, "commit", "-qm", "work"], check=True)
        _reviewed(repo / "sub")
        assert hook("PreShell", command="git push") is None

    def test_a_filter_call_in_the_shell_line_writes_no_receipt(
        self, hook: RunHook, repo: Path
    ) -> None:
        (repo / "justfile").unlink()
        git = _with_remote(repo)
        subprocess.run([*git, "checkout", "-q", "pr"], check=True)
        (repo / "a.txt").write_text("two", encoding="utf-8")
        subprocess.run([*git, "commit", "-qam", "work"], check=True)
        filter_call = "python3 /skills/pr-review/filter_findings.py"
        ran(hook, f"{filter_call} --scope")
        ran(hook, f"{filter_call} <<'JSON'\n[]\nJSON", tool_result="[]")
        assert hook("PreShell", command="git push") is not None

    def test_the_push_check_leaves_the_index_unwritten(
        self, hook: RunHook, repo: Path
    ) -> None:
        git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t"]
        subprocess.run([*git, "add", "-A"], check=True)
        subprocess.run([*git, "commit", "-qm", "init"], check=True)
        os.utime(repo / "a.txt", (1, 1))
        index = repo / ".git" / "index"
        before = index.stat().st_mtime_ns

        hook("PreShell", command="git push")

        assert index.stat().st_mtime_ns == before

    def test_a_repo_without_a_test_command_is_left_alone(
        self, tested: Tested, hook: RunHook, repo: Path
    ) -> None:
        (repo / "justfile").unlink()
        assert tested() is None

    def test_an_orphan_branch_whose_index_holds_no_justfile_is_left_alone(
        self, hook: RunHook, repo: Path
    ) -> None:
        git = _with_remote(repo)
        subprocess.run([*git, "checkout", "-q", "--orphan", "assets"], check=True)
        subprocess.run([*git, "rm", "-rq", "--cached", "."], check=True)
        (repo / "shot.png").write_text("png", encoding="utf-8")
        subprocess.run([*git, "add", "shot.png"], check=True)
        assert hook("PreShell", command="git commit -m x") is None

    @pytest.mark.parametrize(
        ("gate", "removal"),
        [
            ("justfile", "git rm -rq . &&"),
            ("justfile", "cd . && git rm -q -- justfile &&"),
            ("tests/test_a.py", "git rm -rq tests && git add shot.png &&"),
        ],
    )
    def test_a_commit_after_a_git_rm_of_the_gate_files_in_the_same_call_is_left_alone(
        self, hook: RunHook, repo: Path, gate: str, removal: str
    ) -> None:
        if gate != "justfile":
            (repo / "justfile").unlink()
            for name in ["pyproject.toml", "uv.lock", gate]:
                (repo / name).parent.mkdir(exist_ok=True)
                (repo / name).write_text("", encoding="utf-8")
        _with_remote(repo)
        assert hook("PreShell", command=f"{removal} git commit -m x") is None

    @pytest.mark.parametrize(
        "command",
        [
            "git rm -nrq . && git push",
            "git rm -rq * && git push",
            "git rm -q justfile ; git push",
            "git rm -q justfile || git push",
            "! git rm -q justfile && git push",
            "git rm -q --cached justfile && git push",
            "git rm -q justfile && git restore -s HEAD -- justfile && git push",
            "git rm -q justfile && git push",
        ],
    )
    def test_a_git_rm_of_the_justfile_that_may_leave_it_still_needs_the_tests(
        self, hook: RunHook, repo: Path, command: str
    ) -> None:
        git = _with_remote(repo)
        (repo / "a.txt").write_text("two", encoding="utf-8")
        subprocess.run([*git, "commit", "-qam", "work"], check=True)
        _reviewed(repo)
        assert hook("PreShell", command=command) is not None

    def test_does_nothing_with_the_gate_off(
        self,
        tested: Tested,
        hook: RunHook,
        monkeypatch: pytest.MonkeyPatch,
        isolated_config_dir: Path,
    ) -> None:
        monkeypatch.delenv("CLINE_HOOKS_FRONTEND")
        assert tested() is None
        ran(hook, "just")
        assert not (isolated_config_dir / "receipts.json").exists()

    def test_an_overlay_gate_wins_over_the_built_in_gate(
        self,
        tested: Tested,
        hook: RunHook,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        gates = tmp_path / "overlay/shared/test-gates.json"
        gates.parent.mkdir(parents=True)
        gates.write_text(
            json.dumps({"gates": [{"all": ["a.txt"], "command": "make check"}]}),
            encoding="utf-8",
        )
        monkeypatch.setattr(
            "llm_prompts.install._discover_overlay_paths",
            lambda quiet: [tmp_path / "overlay"],
        )
        blocked = tested()
        assert blocked is not None and "make check" in (blocked.block or "")

    @pytest.mark.usefixtures("fresh_submissions")
    def test_an_overlay_submission_command_needs_a_test_run(
        self,
        tested: Tested,
        hook: RunHook,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        gates = tmp_path / "overlay/shared/test-gates.json"
        gates.parent.mkdir(parents=True)
        gates.write_text(
            json.dumps({"submissions": ["submit-change send"]}), encoding="utf-8"
        )
        monkeypatch.setattr(
            "llm_prompts.install._discover_overlay_paths",
            lambda quiet: [tmp_path / "overlay"],
        )
        blocked = tested("submit-change send --now")
        assert blocked is not None
        assert "before submit-change send." in (blocked.block or "")
        assert tested("submit-change send --help") is None
        assert tested("submit-change send --now --help") is None
        assert tested("submit-change list") is None

        ran(hook, "just")
        assert tested("submit-change send --now") is None

    @pytest.mark.parametrize(
        ("config", "gate"),
        [("build = no-op\n", "`just`"), ("build = real\n", "`wrap build`")],
    )
    def test_an_overlay_gate_is_skipped_where_its_unless_file_matches(
        self,
        tested: Tested,
        hook: RunHook,
        repo: Path,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        config: str,
        gate: str,
    ) -> None:
        (repo / "Config").write_text(config, encoding="utf-8")
        gates = tmp_path / "overlay/shared/test-gates.json"
        gates.parent.mkdir(parents=True)
        unless = {"file": "Config", "pattern": r"^build = no-op"}
        gates.write_text(
            json.dumps(
                {
                    "gates": [
                        {"all": ["Config"], "unless": unless, "pattern": "wrap build"}
                    ]
                }
            ),
            encoding="utf-8",
        )
        monkeypatch.setattr(
            "llm_prompts.install._discover_overlay_paths",
            lambda quiet: [tmp_path / "overlay"],
        )
        blocked = tested()
        assert blocked is not None and gate in (blocked.block or "")

    @pytest.mark.parametrize(
        "run",
        [
            "wrap build --jobs 4 --flag -- tool release > /tmp/out.log 2>&1",
            "cd . && timeout 600 tool test",
            "timeout -k 5 --signal=INT 600 wrap build --jobs 4 --flag -- tool release",
        ],
    )
    def test_a_run_matching_the_gate_pattern_counts(
        self,
        tested: Tested,
        hook: RunHook,
        repo: Path,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        run: str,
    ) -> None:
        (repo / "justfile").unlink()
        (repo / "marker").write_text("", encoding="utf-8")
        (repo / "package.json").write_text(
            '{"scripts": {"test": "jest"}}', encoding="utf-8"
        )
        gates = tmp_path / "overlay/shared/test-gates.json"
        gates.parent.mkdir(parents=True)
        pattern = [
            r"wrap build( --flag| --jobs \d+)* -- tool (release|test)",
            "tool test",
        ]
        gates.write_text(
            json.dumps({"gates": [{"all": ["marker"], "pattern": pattern}]}),
            encoding="utf-8",
        )
        monkeypatch.setattr(
            "llm_prompts.install._discover_overlay_paths",
            lambda quiet: [tmp_path / "overlay"],
        )
        blocked = tested()
        assert blocked is not None
        assert all(regex in (blocked.block or "") for regex in pattern)

        ran(hook, "npm test")
        ran(hook, "wrap build -- tool release | cat")
        ran(hook, "wrap build -- tool release && touch a.txt")
        ran(hook, "wrap build --other -- tool release")
        ran(hook, "wrap build '--flag -- tool' release")
        assert tested() is not None
        ran(hook, run)
        assert tested() is None

    @pytest.mark.parametrize(
        ("pattern", "run"),
        [
            ("uv run pytest", "uv run --locked pytest"),
            ("uv run --frozen pytest( .*)?", "uv run --frozen pytest"),
        ],
    )
    def test_a_uv_run_matching_the_gate_pattern_with_or_without_its_options_counts(
        self,
        tested: Tested,
        hook: RunHook,
        repo: Path,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        pattern: str,
        run: str,
    ) -> None:
        (repo / "justfile").unlink()
        (repo / "marker").write_text("", encoding="utf-8")
        gates = tmp_path / "overlay/shared/test-gates.json"
        gates.parent.mkdir(parents=True)
        gates.write_text(
            json.dumps({"gates": [{"all": ["marker"], "pattern": pattern}]}),
            encoding="utf-8",
        )
        monkeypatch.setattr(
            "llm_prompts.install._discover_overlay_paths",
            lambda quiet: [tmp_path / "overlay"],
        )
        assert tested() is not None
        ran(hook, run)
        assert tested() is None

    def test_a_gate_with_a_bad_pattern_blocks_with_its_file(
        self,
        tested: Tested,
        hook: RunHook,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        gates = tmp_path / "overlay/shared/test-gates.json"
        gates.parent.mkdir(parents=True)
        gates.write_text(
            json.dumps({"gates": [{"all": ["a.txt"], "pattern": "tool ("}]}),
            encoding="utf-8",
        )
        monkeypatch.setattr(
            "llm_prompts.install._discover_overlay_paths",
            lambda quiet: [tmp_path / "overlay"],
        )
        ran(hook, "tool test")
        blocked = tested()
        assert blocked is not None
        assert str(gates) in (blocked.block or "")
        assert "`tool (`" in (blocked.block or "")

    def test_a_gate_without_a_command_or_pattern_is_skipped(
        self,
        tested: Tested,
        hook: RunHook,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        gates = tmp_path / "overlay/shared/test-gates.json"
        gates.parent.mkdir(parents=True)
        gates.write_text(json.dumps({"gates": [{"all": ["a.txt"]}]}), encoding="utf-8")
        monkeypatch.setattr(
            "llm_prompts.install._discover_overlay_paths",
            lambda quiet: [tmp_path / "overlay"],
        )
        blocked = tested()
        assert blocked is not None and "`just`" in (blocked.block or "")


def _run_in_processes(task: Callable[[tuple[Path, int]], None], path: Path) -> None:
    """Run ``task`` for 12 indexes in 3 spawned processes and wait for them to exit."""
    pool = multiprocessing.get_context("spawn").Pool(3)
    pool.map(task, [(path, index) for index in range(12)], chunksize=1)
    pool.close()
    pool.join()


def _record(args: tuple[Path, int]) -> None:
    path, index = args
    ReceiptStore(path).record(Path(f"/repo{index}"), str(index))


@pytest.mark.real_io
def test_receipts_from_parallel_sessions_are_all_kept(tmp_path: Path) -> None:
    path = tmp_path / "receipts.json"
    _run_in_processes(_record, path)
    assert all(ReceiptStore(path).fresh(Path(f"/repo{i}"), str(i)) for i in range(12))


def _add_line(args: tuple[Path, int]) -> None:
    path, index = args
    ReceiptStore(path).update(
        Path("/repo"), "lines", lambda old: f"{old or ''}{index}\n"
    )


@pytest.mark.real_io
def test_updates_from_parallel_sessions_are_all_kept(tmp_path: Path) -> None:
    path = tmp_path / "receipts.json"
    _run_in_processes(_add_line, path)
    lines = (ReceiptStore(path).stored(Path("/repo"), "lines") or "").split()
    assert sorted(map(int, lines)) == list(range(12))


@pytest.mark.real_io
def test_a_failed_file_listing_never_matches_a_receipt(tmp_path: Path) -> None:
    assert tree_fingerprint(tmp_path) != tree_fingerprint(tmp_path)


@pytest.mark.real_io
class TestPrimaryCheckoutGuard:
    @pytest.fixture
    def primary(self, repo: Path, monkeypatch: pytest.MonkeyPatch) -> RunHook:
        """Return a hook runner for the primary checkout guard in a delegate, with no frontend set."""
        monkeypatch.delenv("CLINE_HOOKS_FRONTEND", raising=False)
        subprocess.run(
            ["git", "-C", str(repo), "remote", "add", "origin", "."], check=True
        )

        def run(command: str, root: Path = repo) -> HookResult | None:
            return PrimaryCheckoutGuard().on_hook(
                "PreShell",
                logger=LOGGER,
                workspace_roots=[str(root)],
                command=command,
                agent_id="r1",
            )

        return run

    @pytest.mark.parametrize(
        "command", ["git commit -m x", "time git commit -m x", "n=$((n+1)); git push"]
    )
    def test_blocks_changes_to_the_primary_checkout(
        self, primary: RunHook, command: str
    ) -> None:
        blocked = primary(command)
        assert blocked is not None and "worktree" in (blocked.block or "")

    def test_blocks_only_a_fork_or_subagent(self, primary: RunHook, repo: Path) -> None:
        lead = PrimaryCheckoutGuard().on_hook(
            "PreShell",
            logger=LOGGER,
            workspace_roots=[str(repo)],
            command="git reset --hard HEAD",
        )
        assert lead is None
        subagent = PrimaryCheckoutGuard().on_hook(
            "PreShell",
            logger=LOGGER,
            workspace_roots=[str(repo)],
            command="git reset --hard HEAD",
            agent_id="a1",
        )
        assert subagent is not None

    def test_allows_reads_fast_forwards_and_worktree_commands(
        self, primary: RunHook
    ) -> None:
        for command in [
            "git status",
            "git merge --ff-only b",
            "git pull --ff-only",
            "git worktree add ../w",
            "git branch -d b",
            "git stash list",
            "just",
        ]:
            assert primary(command) is None, command

    def test_allows_reapplying_what_an_update_set_aside(
        self, primary: RunHook, repo: Path
    ) -> None:
        (repo / "a.txt").write_text("a\n")
        identity = ["-c", "user.name=t", "-c", "user.email=t@t"]
        for args in (
            ["add", "a.txt"],
            [*identity, "commit", "-qm", "base"],
            ["switch", "-qc", "llm-prompts/conflict-0123"],
        ):
            subprocess.run(["git", "-C", str(repo), *args], check=True)
        (repo / "saved.txt").write_text("saved\n")
        for args in (
            ["add", "saved.txt"],
            [*identity, "commit", "-qm", "saved"],
            ["switch", "-q", "-"],
        ):
            subprocess.run(["git", "-C", str(repo), *args], check=True)
        (repo / "a.txt").write_text("edited\n")
        subprocess.run(
            ["git", "-C", str(repo), *identity, "stash", "push", "-qm", KEPT_STASH],
            check=True,
        )

        for line in saved_conflicts(repo):
            assert primary(line.partition("reapply them with: ")[2]) is None
        assert primary("git stash apply stash@{0}") is None
        assert primary("git rebase --continue") is not None
        assert primary("git rebase main llm-prompts/conflict-0123") is not None
        assert primary("git reset --hard llm-prompts/conflict-0123") is not None

    def test_blocks_the_reapply_command_with_nothing_set_aside(
        self, primary: RunHook
    ) -> None:
        assert primary("git rebase main llm-prompts/conflict-0123") is not None
        assert primary("git rebase --continue") is not None

    def test_blocks_gh_pr_create_and_stash_pop(self, primary: RunHook) -> None:
        assert primary("gh pr create --draft") is not None
        assert primary("git stash pop") is not None
        assert primary("git stash pop && git stash push -u") is not None

    @pytest.mark.parametrize(
        "command",
        [
            "git stash push -u -m x && git merge --ff-only b && git stash pop",
            "git stash && git merge --ff-only b; git stash apply",
        ],
    )
    def test_allows_popping_a_stash_the_same_line_pushed(
        self, primary: RunHook, command: str
    ) -> None:
        assert primary(command) is None

    def test_blocks_popping_a_stash_pushed_in_another_checkout(
        self, primary: RunHook, tmp_path: Path
    ) -> None:
        other = tmp_path / "other"
        subprocess.run(["git", "init", "-q", str(other)], check=True)
        assert primary(f"git -C {other} stash && git stash pop") is not None

    def test_allows_help_calls(self, primary: RunHook) -> None:
        for command in [
            "gh pr create --help",
            "gh pr create -h",
            "gh pr create --draft --body example --help",
            "git commit --help",
        ]:
            assert primary(command) is None, command

    def test_blocks_a_help_flag_used_as_an_option_value(self, primary: RunHook) -> None:
        for command in [
            "gh pr create --title -h",
            "gh pr create --body --help",
            "git commit -m --help",
            "git commit -m -h",
        ]:
            assert primary(command) is not None, command

    def test_blocks_a_forced_branch_move_but_not_a_branch_delete(
        self, primary: RunHook
    ) -> None:
        assert primary("git branch -f main HEAD~1") is not None
        assert primary("git branch --force main HEAD~1") is not None
        assert primary("git branch -fM old new") is not None
        assert primary("git branch -d done") is None

    def test_the_exact_same_command_again_stays_blocked(self, primary: RunHook) -> None:
        first = primary("git commit -m y")
        assert first is not None and "MUST NOT retry" in (first.block or "")
        assert primary("git commit -m y") is not None

    def test_allows_everything_in_a_linked_worktree(
        self, primary: RunHook, repo: Path, tmp_path: Path
    ) -> None:
        git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t"]
        subprocess.run(
            [*git, "commit", "-q", "--allow-empty", "-m", "init"], check=True
        )
        subprocess.run(
            [*git, "worktree", "add", "-q", "-b", "w", str(tmp_path / "w")], check=True
        )
        assert primary("git commit -m x", tmp_path / "w") is None
        assert primary(f"cd {tmp_path / 'w'} && git rebase main") is None

    def test_blocks_a_git_dash_c_call_into_the_primary_checkout(
        self,
        primary: RunHook,
        repo: Path,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t"]
        subprocess.run(
            [*git, "commit", "-q", "--allow-empty", "-m", "init"], check=True
        )
        subprocess.run(
            [*git, "worktree", "add", "-q", "-b", "w", str(tmp_path / "w")], check=True
        )
        assert primary(f"git -C {repo} commit -m x", tmp_path / "w") is not None
        assert primary(f"git -C{repo} commit -m x", tmp_path / "w") is not None
        assert (
            primary(f"git -C {repo.parent} -C {repo.name} commit -m x", tmp_path / "w")
            is not None
        )
        assert primary(f"git -C {repo} log -C", tmp_path / "w") is None
        monkeypatch.setenv("PRIMARY_REPO", str(repo))
        assert primary("git -C $PRIMARY_REPO commit -m y", tmp_path / "w") is not None
        monkeypatch.setenv("HOME", str(repo.parent))
        assert primary(f"git -C ~/{repo.name} commit -m z", tmp_path / "w") is not None
        assert (
            primary(f"git --work-tree={repo} commit -m w", tmp_path / "w") is not None
        )
        assert (
            primary(f"git --git-dir {repo}/.git commit -m v", tmp_path / "w")
            is not None
        )


@pytest.mark.real_io
def test_import_skips_the_shell_parser() -> None:
    check = (
        "import sys, llm_prompts.guards.commit_guard; "
        "print(sorted({'bashlex', 'jinja2'} & set(sys.modules)))"
    )
    completed = subprocess.run(
        [sys.executable, "-c", check], capture_output=True, text=True, check=True
    )
    assert completed.stdout.strip() == "[]"


@pytest.mark.real_io
def test_import_skips_the_sync_module() -> None:
    check = (
        "import sys, llm_prompts.guards.commit_guard; "
        "print('llm_prompts.git.main_sync' in sys.modules)"
    )
    completed = subprocess.run(
        [sys.executable, "-c", check], capture_output=True, text=True, check=True
    )
    assert completed.stdout.strip() == "False"


@pytest.mark.real_io
@pytest.mark.usefixtures("guards_on")
def test_push_of_another_ref_checks_the_tests_ran_on_that_ref(
    hook: RunHook, repo: Path
) -> None:
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run([*git, "commit", "-qm", "x"], check=True)
    subprocess.run([*git, "branch", "other"], check=True)
    subprocess.run([*git, "switch", "-q", "-c", "work"], check=True)
    (repo / "a.txt").write_text("two", encoding="utf-8")
    subprocess.run([*git, "commit", "-qam", "y"], check=True)
    ran(hook, "just")
    assert hook("PreShell", command="git push origin work") is None
    blocked = hook("PreShell", command="git push origin other")
    assert blocked is not None and "see them pass" in (blocked.block or "")
    subprocess.run([*git, "switch", "-q", "other"], check=True)
    ran(hook, "just")
    subprocess.run([*git, "switch", "-q", "work"], check=True)
    assert hook("PreShell", command="git push origin other") is None


def _git_commit(repo: Path, *args: str) -> None:
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run([*git, *args], check=True, capture_output=True)


@pytest.mark.real_io
def test_ref_fingerprint_matches_the_checkout_with_a_submodule_and_eol_filters(
    repo: Path,
) -> None:
    sub = repo / "sub"
    sub.mkdir()
    subprocess.run(["git", "init", "-q", str(sub)], check=True)
    _git_commit(sub, "commit", "-q", "--allow-empty", "-m", "one")
    (repo / ".gitattributes").write_text("*.txt text eol=crlf\n", encoding="utf-8")
    (repo / "a.txt").write_text("one\n", encoding="utf-8")
    _git_commit(repo, "add", "-A")
    _git_commit(repo, "commit", "-qm", "x")
    (repo / "a.txt").unlink()
    _git_commit(repo, "checkout", "a.txt")
    assert (repo / "a.txt").read_bytes() == b"one\r\n"
    assert tree_fingerprint(repo, ref="HEAD") == tree_fingerprint(repo)


@pytest.mark.real_io
@pytest.mark.usefixtures("guards_on")
def test_push_of_several_refs_needs_a_test_run_on_each(
    hook: RunHook, repo: Path
) -> None:
    _git_commit(repo, "add", "-A")
    _git_commit(repo, "commit", "-qm", "x")
    _git_commit(repo, "branch", "other")
    _git_commit(repo, "switch", "-q", "-c", "work")
    (repo / "a.txt").write_text("two", encoding="utf-8")
    _git_commit(repo, "commit", "-qam", "y")
    ran(hook, "just")
    blocked = hook("PreShell", command="git push origin work other")
    assert blocked is not None and "see them pass" in (blocked.block or "")


@pytest.mark.real_io
@pytest.mark.usefixtures("guards_on")
def test_push_of_another_ref_takes_the_test_command_from_that_ref(
    hook: RunHook, repo: Path
) -> None:
    _git_commit(repo, "add", "-A")
    _git_commit(repo, "commit", "-qm", "x")
    _git_commit(repo, "switch", "-q", "-c", "nogate")
    _git_commit(repo, "rm", "-q", "justfile")
    _git_commit(repo, "commit", "-qm", "y")
    _git_commit(repo, "switch", "-q", "-")
    assert hook("PreShell", command="git push origin nogate") is None


def test_start_marks_are_kept_within_a_size_budget() -> None:
    snapshot = {f"file{i}": "0" * 64 for i in range(100)}
    marks = None
    for index in range(64):
        marks = commit_guard._add_mark(str(index), snapshot, marks)
    assert marks is not None
    assert len(marks) <= commit_guard._MARKS_CHARS
    assert "63" in json.loads(marks)


def _branch_of_two_commits(repo: Path) -> tuple[list[str], str, str]:
    """Return the git command, and the shas of commits `one` and `two` on top of `origin/main`."""
    git = _with_remote(repo)
    shas = []
    for name in ("one", "two"):
        (repo / f"{name}.txt").write_text(name, encoding="utf-8")
        _git_commit(repo, "add", name + ".txt")
        _git_commit(repo, "commit", "-qm", name)
        shas.append(_head(git))
    return git, shas[0], shas[1]


def _head(git: list[str]) -> str:
    return subprocess.run(
        [*git, "rev-parse", "HEAD"], check=True, capture_output=True, text=True
    ).stdout.strip()


def _reword_tip(git: list[str], message: str) -> str:
    subprocess.run([*git, "commit", "-q", "--amend", "-m", message], check=True)
    return _head(git)


@pytest.mark.real_io
def test_a_commit_clean_review_follows_a_reworded_message(repo: Path) -> None:
    git, _, two = _branch_of_two_commits(repo)
    assert record_commit_review(repo, REVIEW_SCOPED, two) == 0
    assert record_review(repo, REVIEW_MESSAGE_FINDINGS, two) == 0
    assert record_commit_review(repo, REVIEWED, two) == FINDINGS_REFUSED
    assert two in uncovered_commits(repo)

    new = _reword_tip(git, "two, reworded")
    assert record_commit_review(repo, REVIEW_SCOPED, new) == 0
    assert record_commit_review(repo, REVIEWED, new) == 0
    assert record_commit_review(repo, REVIEWED, two) == FINDINGS_REFUSED
    assert new not in uncovered_commits(repo)


@pytest.mark.real_io
def test_a_message_finding_blocks_the_branch_until_its_commit_is_reworded(
    repo: Path,
) -> None:
    git, one, two = _branch_of_two_commits(repo)
    for sha in (one, two):
        for command in (REVIEW_SCOPED, REVIEWED):
            assert record_commit_review(repo, command, sha) == 0
    assert reviewed(repo)
    assert record_review(repo, REVIEW_MESSAGE_FINDINGS, one) == 0
    assert has_findings(repo, review_key(repo))
    assert not reviewed(repo)

    _reword_tip(git, "two, reworded")
    assert not reviewed(repo)

    assert record_review(repo, REVIEW_MESSAGE_FINDINGS, _head(git)) == 0
    new = _reword_tip(git, "two, reworded again")
    for command in (REVIEW_SCOPED, REVIEWED):
        assert record_commit_review(repo, command, new) == 0
    assert not reviewed(repo)
    assert record_review(repo, REVIEW_DECLINED) == 0
    assert reviewed(repo)


@pytest.mark.real_io
def test_a_reword_leaves_no_whole_diff_reviewer_once_commit_reviews_cover_the_head(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    git, one, two = _branch_of_two_commits(repo)
    monkeypatch.setenv("PI_SESSION_ID", "reviewer")
    for command in (REVIEW_SCOPED, REVIEWED):
        assert record_review(repo, command) == 0
    assert review_by(repo)
    assert record_review(repo, REVIEW_MESSAGE_FINDINGS, two) == 0

    new = _reword_tip(git, "two, reworded")
    for sha in (one, new):
        for command in (REVIEW_SCOPED, REVIEWED):
            assert record_commit_review(repo, command, sha) == 0
    assert reviewed(repo)
    assert review_by(repo) == {}


@pytest.mark.real_io
def test_rewording_a_flagged_commit_does_not_revive_an_older_clean_review(
    repo: Path,
) -> None:
    git, _, two = _branch_of_two_commits(repo)
    for command in (REVIEW_SCOPED, REVIEWED):
        assert record_commit_review(repo, command, two) == 0
        assert record_review(repo, command) == 0
    assert reviewed(repo)
    assert record_review(repo, REVIEW_MESSAGE_FINDINGS, two) == 0

    new = _reword_tip(git, "two, reworded")
    assert not reviewed(repo)
    assert new in uncovered_commits(repo)


@pytest.mark.real_io
def test_a_code_finding_stays_after_a_reword(repo: Path) -> None:
    git, _, two = _branch_of_two_commits(repo)
    assert record_commit_review(repo, REVIEW_FINDINGS, two) == 0
    new = _reword_tip(git, "two, reworded")
    assert record_commit_review(repo, REVIEWED, new) == FINDINGS_REFUSED


@pytest.mark.real_io
def test_declining_a_commit_clears_its_message_finding(repo: Path) -> None:
    _, _, two = _branch_of_two_commits(repo)
    assert record_review(repo, REVIEW_MESSAGE_FINDINGS, two) == 0
    assert record_commit_review(repo, REVIEWED, two) == FINDINGS_REFUSED
    assert record_commit_review(repo, REVIEW_DECLINED, two) == 0
    assert record_commit_review(repo, REVIEWED, two) == 0
