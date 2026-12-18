from __future__ import annotations

import subprocess
from unittest.mock import patch

import pytest

from llm_prompts.github import ready_wait
from llm_prompts.watch.core.source import WatchError

DISPATCH = [
    ready_wait._gh(),
    "api",
    "repos/octo/widgets/dispatches",
    "-f",
    "event_type=threads-recheck",
]


def test_no_open_threads_asks_ci_to_repair_the_threads_label() -> None:
    with (
        patch.object(ready_wait, "unresolved_threads", return_value=[]),
        patch("subprocess.run") as run,
    ):
        assert ready_wait.thread_blockers("octo/widgets", 7) == []
    assert run.call_args.args[0] == DISPATCH


@pytest.mark.parametrize(
    "error", [subprocess.CalledProcessError(1, "gh"), OSError("no gh")]
)
def test_a_failed_dispatch_only_logs(
    capsys: pytest.CaptureFixture[str], error: Exception
) -> None:
    with (
        patch.object(ready_wait, "unresolved_threads", return_value=[]),
        patch("subprocess.run", side_effect=error),
    ):
        assert ready_wait.thread_blockers("octo/widgets", 7) == []
    assert "threads-recheck" in capsys.readouterr().err


def test_open_or_unreadable_threads_send_no_dispatch() -> None:
    with patch("subprocess.run") as run:
        with patch.object(ready_wait, "unresolved_threads", return_value=["u"]):
            assert ready_wait.thread_blockers("octo/widgets", 7)
        with patch.object(
            ready_wait, "unresolved_threads", side_effect=WatchError("x")
        ):
            assert ready_wait.thread_blockers("octo/widgets", 7)
    run.assert_not_called()
