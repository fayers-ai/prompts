from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from llm_prompts.tools.env.plugin_load import report_installed

if TYPE_CHECKING:
    from pathlib import Path

    from conftest import FakeSubprocess


def test_update_lists_each_plugin_that_fails_to_load_and_does_not_report_success(
    tmp_path: Path,
    fake_subprocess: FakeSubprocess,
    capsys: pytest.CaptureFixture[str],
) -> None:
    failure = "External plugin bash-shape from llm-prompts-personal failed to load"
    python = tmp_path / "bin" / "python"
    fake_subprocess.on_match(
        lambda argv: argv[0] == str(python) and "get_plugin_load_failures" in argv[-1],
        stdout=f"{failure}\n",
    )

    with pytest.raises(SystemExit) as raised:
        report_installed(python, check_plugins=True)

    assert getattr(raised.value, "reason", None) == "plugin_load_failed"
    assert failure in str(raised.value)
    assert "All tools installed successfully." not in capsys.readouterr().out
