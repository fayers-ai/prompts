"""Tests for the `fai-prompts` command names, their old names and help."""

from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import ANY, patch

from conftest import run_capturing_exit
import pytest

from llm_prompts.cli import main
from llm_prompts.github import pr

if TYPE_CHECKING:
    from pathlib import Path

    from conftest import FakeSubprocess


class TestCheckSubcommand:
    @pytest.mark.parametrize("argv", [["dev", "check"], ["check"]])
    def test_check_dispatches_to_run_size_check(self, argv: list[str]) -> None:
        with (
            patch("sys.argv", ["llm-prompts", *argv]),
            patch("llm_prompts.cli._run_size_check") as mock_check,
            patch("llm_prompts.cli._run_extension_factory_check"),
            patch("llm_prompts.cli._run_template_lint_check") as mock_lint,
        ):
            main()
        mock_check.assert_called_once_with()
        mock_lint.assert_called_once_with()

    def test_check_dispatches_to_run_extension_factory_check(self) -> None:
        with (
            patch("sys.argv", ["llm-prompts", "dev", "check"]),
            patch("llm_prompts.cli._run_size_check"),
            patch("llm_prompts.cli._run_extension_factory_check") as mock_check,
            patch("llm_prompts.cli._run_template_lint_check") as mock_lint,
        ):
            main()
        mock_check.assert_called_once_with()
        mock_lint.assert_called_once_with()


class TestHelp:
    @pytest.mark.parametrize(
        ("argv", "listed", "hidden"),
        [
            ([], "dev", "check"),
            ([], "dev", "size-report"),
            ([], "dev", "benchmark"),
            ([], "update", "session-telemetry"),
            ([], "update", "review-receipt"),
            ([], "update", "test-receipt"),
            ([], "contribute", "pr"),
            ([], "settings", "doctor"),
            (["contribute"], "ready", "unready"),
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


class TestQualityCheckSubcommand:
    @pytest.mark.parametrize(("block", "code"), [("", 0), ("BLOCKED", 1)])
    def test_quality_check_prints_the_block_and_exits_1_on_one(
        self, capsys: pytest.CaptureFixture[str], block: str, code: int
    ) -> None:
        with (
            patch("sys.argv", ["llm-prompts", "quality-check", "--base", "main"]),
            patch("llm_prompts.guards.receipts.gate_label", return_value="just"),
            patch(
                "llm_prompts.guards.quality_gate.quality_block", return_value=block
            ) as mock_block,
        ):
            assert run_capturing_exit(main) == code
        mock_block.assert_called_once_with(ANY, "just", "main")
        assert capsys.readouterr().out == (f"{block}\n" if block else "")


class TestReadyWait:
    @pytest.mark.parametrize(
        "argv",
        [
            ["contribute", "ready", "7", "--tool", "a", "--tier", "agent", "--wait"],
            ["pr", "7", "--tool", "a", "--tier", "agent"],
        ],
    )
    def test_ready_wait_and_the_old_pr_name_reach_run_pr(
        self, tmp_path: Path, argv: list[str]
    ) -> None:
        with (
            patch("sys.argv", ["llm-prompts", *argv]),
            patch(
                "llm_prompts.cli._contribute_target",
                return_value=(tmp_path, "src/pkg/prompts/"),
            ),
            patch("llm_prompts.github.pr.run_pr", return_value=0) as mock_pr,
        ):
            assert main() == 0
        mock_pr.assert_called_once_with(tmp_path, "src/pkg/prompts/", 7, "agent")

    def test_ready_wait_in_another_repo_runs_from_its_checkout(
        self, tmp_path: Path
    ) -> None:
        argv = ["contribute", "ready", "7", "--repo", "o/ci", "--tier", "agent"]
        with (
            patch("sys.argv", ["llm-prompts", *argv, "--wait"]),
            patch("llm_prompts.cli.checkout_of", return_value=tmp_path) as checkout,
            patch("llm_prompts.github.pr.run_pr", return_value=0) as mock_pr,
        ):
            assert main() == 0
        checkout.assert_called_once_with("o/ci")
        mock_pr.assert_called_once_with(tmp_path, "", 7, "agent")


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
    assert err.startswith(f"usage: fai-prompts {' '.join(argv)} ")
    assert "bad level" in err


def test_ready_wait_in_another_repo_reviews_the_pr_checked_out_there(
    tmp_path: Path, fake_subprocess: FakeSubprocess
) -> None:
    fake_subprocess.on(
        "gh",
        "pr",
        "view",
        stdout='{"state": "OPEN", "headRefName": "feat/x", "baseRefName": "main"}',
    )
    fake_subprocess.on("branch", "--show-current", stdout="feat/x\n")
    with (
        patch("llm_prompts.github.pr.require_judge"),
        patch("llm_prompts.github.pr.review_and_fix", return_value=False) as review,
    ):
        assert pr.run_pr(tmp_path, "", 7, "agent") == 1
    assert review.call_args.args[0] == tmp_path


def test_ready_without_tier_or_undo_is_refused(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with patch(
        "sys.argv", ["llm-prompts", "contribute", "ready", "3", "--repo", "o/ci"]
    ):
        assert run_capturing_exit(main) == 2
    err = capsys.readouterr().err
    assert "ready needs --tier, or --undo." in err
    assert (
        "fai-prompts contribute ready <number> --tool NAME --tier agent --wait" in err
    )


def test_ready_help_shows_a_tier_example(
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("COLUMNS", "200")
    with patch("sys.argv", ["llm-prompts", "contribute", "ready", "--help"]):
        assert run_capturing_exit(main) == 0
    assert "fai-prompts contribute ready <number> --tool NAME --tier agent --wait" in (
        capsys.readouterr().out
    )


class TestFaiPromptsName:
    def test_the_old_name_warns_and_names_the_new_one(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        from llm_prompts.cli import main_deprecated

        with (
            patch("sys.argv", ["llm-prompts", "--version"]),
            patch("llm_prompts.cli.main", return_value=0) as run,
        ):
            assert main_deprecated() == 0
        run.assert_called_once_with()
        err = capsys.readouterr().err
        assert "llm-prompts" in err
        assert "deprecated" in err
        assert "fai-prompts" in err

    def test_help_and_version_name_fai_prompts(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        with patch("sys.argv", ["fai-prompts", "--version"]):
            assert run_capturing_exit(main) == 0
        assert capsys.readouterr().out.startswith("fai-prompts ")
        with patch("sys.argv", ["fai-prompts", "check", "-h"]):
            assert run_capturing_exit(main) == 0
        assert "usage: fai-prompts check" in capsys.readouterr().out

    @pytest.mark.parametrize(
        "args", [["--help"], ["dev", "--help"], ["dev", "benchmark", "--help"]]
    )
    def test_help_never_names_the_old_command(
        self, capsys: pytest.CaptureFixture[str], args: list[str]
    ) -> None:
        with patch("sys.argv", ["fai-prompts", *args]):
            assert run_capturing_exit(main) == 0
        assert "llm-prompts" not in capsys.readouterr().out

    def test_the_new_name_is_a_console_script(self) -> None:
        from pathlib import Path
        import tomllib

        root = Path(__file__).resolve().parents[2]
        scripts = tomllib.loads((root / "pyproject.toml").read_text())["project"][
            "scripts"
        ]
        assert scripts["fai-prompts"] == "llm_prompts.cli:main"
        assert scripts["llm-prompts"] == "llm_prompts.cli:main_deprecated"
