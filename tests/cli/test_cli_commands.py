"""Tests for the `llm-prompts` command names, their old names and help."""

from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import patch

from conftest import run_capturing_exit
import pytest

from llm_prompts.cli import main

if TYPE_CHECKING:
    from pathlib import Path


class TestCheckSubcommand:
    @pytest.mark.parametrize("argv", [["dev", "check"], ["check"]])
    def test_check_dispatches_to_run_size_check(self, argv: list[str]) -> None:
        with (
            patch("sys.argv", ["llm-prompts", *argv]),
            patch("llm_prompts.cli._run_size_check") as mock_check,
            patch("llm_prompts.cli._run_extension_factory_check"),
        ):
            main()
        mock_check.assert_called_once_with()

    def test_check_dispatches_to_run_extension_factory_check(self) -> None:
        with (
            patch("sys.argv", ["llm-prompts", "dev", "check"]),
            patch("llm_prompts.cli._run_size_check"),
            patch("llm_prompts.cli._run_extension_factory_check") as mock_check,
        ):
            main()
        mock_check.assert_called_once_with()


class TestHelp:
    @pytest.mark.parametrize(
        ("argv", "listed", "hidden"),
        [
            ([], "dev", "check"),
            ([], "dev", "size-report"),
            ([], "dev", "benchmark"),
            ([], "update", "session-telemetry"),
            ([], "update", "review-receipt"),
        ],
    )
    def test_help_lists_only_public_commands(
        self,
        capsys: pytest.CaptureFixture[str],
        argv: list[str],
        listed: str,
        hidden: str,
    ) -> None:
        with patch("sys.argv", ["llm-prompts", *argv, "--help"]):
            assert run_capturing_exit(main) == 0
        out = capsys.readouterr().out
        commands = out.split("{", 1)[1].split("}", 1)[0].split(",")
        assert listed in commands
        assert hidden not in commands
        assert f"\n    {hidden} " not in out


class TestSizeReportSubcommand:
    def test_size_report_prints_the_report_for_the_base_root(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        with (
            patch(
                "sys.argv",
                ["llm-prompts", "dev", "size-report", "--base-root", str(tmp_path)],
            ),
            patch(
                "llm_prompts.size.report.build_report", return_value="REPORT"
            ) as mock_report,
        ):
            main()
        mock_report.assert_called_once_with(tmp_path)
        assert capsys.readouterr().out == "REPORT\n"


@pytest.mark.parametrize("argv", [["dev", "benchmark"], ["benchmark"]])
def test_a_benchmark_option_error_shows_the_invoked_usage(
    capsys: pytest.CaptureFixture[str], argv: list[str]
) -> None:
    with (
        patch("sys.argv", ["llm-prompts", *argv]),
        patch(
            "llm_prompts.benchmark.command.RunOptions.from_args",
            side_effect=ValueError("bad level"),
        ),
    ):
        assert run_capturing_exit(main) == 2
    err = capsys.readouterr().err
    assert err.startswith(f"usage: llm-prompts {' '.join(argv)} ")
    assert "bad level" in err
