"""Tests for the commit receipt guard's detection of test runs and pushes behind env prefixes, echoed exit codes and syntax bashlex cannot parse, and its blocks of chained pushes."""

from __future__ import annotations

import pytest
from test_commit_guard import RunHook, Tested, guards_on, hook, ran, repo, tested

__all__ = ["guards_on", "hook", "repo", "tested"]


@pytest.mark.real_io
@pytest.mark.usefixtures("guards_on")
class TestPrefixedTestRuns:
    @pytest.mark.parametrize(
        "command",
        [
            "env -u CLINE_HOOKS_SERVER -u NODE_OPTIONS just",
            "env A=1 just",
            "env -i HOME=/tmp just",
            "CI=1 just",
            "CLINE_HOOKS_SERVER=0 just > j.log 2>&1; echo exit $?",
            "CLINE_HOOKS_SERVER=0 just > j.log 2>&1; echo exit $?; tail j.log; rm j.log",
            "rm j.log && CLINE_HOOKS_SERVER=0 just > j.log 2>&1; echo exit $?",
            "just &> j.log; echo exit $?; rm j.log",
            "time just",
            "n=$((n+1)); just",
        ],
    )
    def test_a_run_counts_behind_an_env_prefix(
        self, tested: Tested, hook: RunHook, command: str
    ) -> None:
        ran(hook, command, tool_result="exit 0\n")
        assert tested() is None

    @pytest.mark.parametrize(
        "command",
        [
            "n=$((n+1)); git push",
            "time git push",
            "{ s=0; git push > b.log || s=$?; (exit $((s ? s : 0))); }",
        ],
    )
    def test_a_push_bashlex_cannot_parse_still_needs_a_test_run(
        self, tested: Tested, command: str
    ) -> None:
        blocked = tested(command)
        assert blocked is not None and "redirected to a file" in (blocked.block or "")

    @pytest.mark.parametrize("command", ["unset A && just", "unset A B; just"])
    def test_a_run_counts_after_unset(
        self, tested: Tested, hook: RunHook, command: str
    ) -> None:
        ran(hook, command)
        assert tested() is None

    @pytest.mark.parametrize(
        ("command", "tool_result"),
        [
            ("env just --list", None),
            ("env -u A just | tail", None),
            ("env echo just", None),
            ("env -C /tmp just", None),
            ("env PATH=/tmp just", None),
            ("env -i PATH=/usr/bin just", None),
            ("env JUST_DRY_RUN=1 just", None),
            ("env A=1 PYTEST_ADDOPTS=--co just", None),
            ("PATH=/tmp just", None),
            ("JUST_UNSTABLE=1 just", None),
            ("A=1 PYTEST_ADDOPTS=--co just", None),
            ("cd . && JUST_DRY_RUN=1 just", None),
            ("unset A && just lint", None),
            ("just > j.log 2>&1; echo exit $?", "exit 1\n"),
            ("just && rm j.log > j.log; echo exit $?", "exit 0\n"),
            ("just > j.log 2>&1; echo exit $?; tail j.log", "exit 1\nexit 0\n"),
            ("echo rc=0; just > j.log 2>&1; echo rc=$?; tail j.log", "rc=0\nrc=1\n"),
            ("cat old.log; just > j.log 2>&1; echo rc=$?; rm j.log", "rc=0\nrc=1\n"),
            (
                'touch "$(echo rc=0 >&2)" && just > j.log 2>&1; echo rc=$?; true',
                "rc=0\nrc=1\n",
            ),
            ("touch a > b && just > j.log 2>&1; echo rc=$?; true", "rc=0\nrc=1\n"),
            ("just 2> e.log; echo rc=$?; true", "rc=0\n"),
            ("just > j.log; echo rc=$?; true", "rc=0\n"),
        ],
    )
    def test_a_prefixed_run_that_is_not_the_test_run_does_not_count(
        self, tested: Tested, hook: RunHook, command: str, tool_result: str | None
    ) -> None:
        ran(hook, command, tool_result=tool_result)
        assert tested() is not None

    @pytest.mark.parametrize(
        ("echo", "printed"),
        [
            ('; echo "exit=$?"', "exit=0"),
            ("; echo 'rc='$?", "rc=0"),
            ('; echo "exit code: $?"', "exit code: 0"),
            ("; rc=$?; echo rc=$rc", "rc=0"),
            ('; status=$?; echo "status ${status}"', "status 0"),
            ("\necho rc=$?", "rc=0"),
        ],
    )
    def test_a_redirected_run_counts_with_any_echo_of_its_exit_status(
        self, tested: Tested, hook: RunHook, echo: str, printed: str
    ) -> None:
        command = f"just > j.log 2>&1{echo}"
        ran(hook, command, tool_result=f"{printed.replace('0', '1')}\n")
        assert tested() is not None
        ran(hook, command, tool_result=f"{printed}\n")
        assert tested() is None

    @pytest.mark.parametrize(
        "setup",
        [
            "log=$(mktemp) && ",
            "cd . && log=$(mktemp -d) && ",
            'log=$(mktemp) && echo "$log" && ',
        ],
    )
    def test_an_echoed_run_counts_after_a_mktemp_log_file(
        self, tested: Tested, hook: RunHook, setup: str
    ) -> None:
        ran(hook, f'{setup}just > "$log" 2>&1; echo rc=$?', tool_result="rc=0\n")
        assert tested() is None

    @pytest.mark.parametrize(
        "setup",
        [
            "log=$(echo rc=0) && ",
            "log=$(mktemp rc=XXX) && ",
            'log=$(mktemp) && echo "$other" && ',
            "log=$(mktemp) && echo rc=0 && ",
        ],
    )
    def test_an_echoed_run_does_not_count_after_other_setup(
        self, tested: Tested, hook: RunHook, setup: str
    ) -> None:
        ran(hook, f'{setup}just > "$log" 2>&1; echo rc=$?', tool_result="rc=0\nrc=1\n")
        assert tested() is not None

    @pytest.mark.parametrize("echo", ["; rc=$?; echo rc=$other", '; echo "rc=$? $?"'])
    def test_an_echo_that_does_not_print_the_exit_status_once_does_not_count(
        self, tested: Tested, hook: RunHook, echo: str
    ) -> None:
        ran(hook, f"just > j.log 2>&1{echo}", tool_result="rc=0\n")
        assert tested() is not None

    def test_a_block_of_a_chained_push_says_no_step_ran(
        self, tested: Tested, hook: RunHook
    ) -> None:
        alone = tested()
        chained = tested("sed -i s/a/b/ f && git push")
        assert chained is not None and chained.block is not None
        assert alone is not None and alone.block is not None
        assert "No other step ran either" in chained.block.splitlines()[0]
        assert "No other step" not in alone.block.splitlines()[0]


@pytest.mark.real_io
@pytest.mark.usefixtures("guards_on")
class TestPrefixedNarrowRuns:
    @pytest.mark.parametrize(
        "command",
        [
            "timeout 600 just test -k one",
            "env A=1 just test",
            "uv run --frozen just test",
        ],
    )
    def test_a_narrower_run_counts_behind_a_prefix(
        self, tested: Tested, hook: RunHook, command: str
    ) -> None:
        ran(hook, command, tool_result="3 passed in 0.1s\n")
        assert tested() is None

    @pytest.mark.parametrize("command", ["just lint"])
    def test_another_recipe_or_a_changed_path_does_not_count(
        self, tested: Tested, hook: RunHook, command: str
    ) -> None:
        ran(hook, command, tool_result="3 passed in 0.1s\n")
        assert tested() is not None
