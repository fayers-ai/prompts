from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import patch

import pytest
from support.contribute_patch import patch_contribute, set_contribute

from llm_prompts.github import contribute
from llm_prompts.github.contribute.adr import touches_adr

if TYPE_CHECKING:
    from pathlib import Path


pytestmark = pytest.mark.usefixtures("no_open_threads")


@pytest.fixture
def no_open_threads(monkeypatch: pytest.MonkeyPatch) -> None:
    set_contribute(monkeypatch, "thread_blockers", lambda _slug, _number: [])


def _ready(
    tmp_path: Path, tier: str, *, adr: bool, enabled: bool = True
) -> list[list[str]]:
    set_contribute_adr = patch_contribute("touches_adr", return_value=adr)
    with (
        patch_contribute("GithubPrSource") as source,
        patch("llm_prompts.github.api.merge_state", return_value="auto-merge on"),
        patch_contribute(
            "_run_with_retries",
            side_effect=["review:agent\nreview:human", "", "", ""],
        ) as run,
        set_contribute_adr,
        patch_contribute("configured", return_value=enabled),
    ):
        source.return_value.poll.return_value = {
            "ci": "pending",
            "labels": "",
            "conflicts": "false",
            "auto_merge": "false",
        }
        assert contribute.run_ready(tmp_path, 7, tier, "octo/widgets") == 0
    return [c.args[0] for c in run.call_args_list]


def _added_label(commands: list[list[str]]) -> str:
    edit = next(c for c in commands if "--add-label" in c)
    return edit[edit.index("--add-label") + 1]


@pytest.mark.real_io
def test_adr_change_swaps_the_tier_to_human_and_says_why(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    commands = _ready(tmp_path, "agent", adr=True)

    assert _added_label(commands) == "review:human"
    assert "docs/adr/" in capsys.readouterr().out.splitlines()[0]


@pytest.mark.real_io
def test_no_adr_change_keeps_the_requested_tier(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    commands = _ready(tmp_path, "agent", adr=False)

    assert _added_label(commands) == "review:agent"
    assert "docs/adr/" not in capsys.readouterr().out


@pytest.mark.real_io
def test_adr_change_keeps_the_tier_when_adr_review_is_off(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    commands = _ready(tmp_path, "agent", adr=True, enabled=False)

    assert _added_label(commands) == "review:agent"
    assert "docs/adr/" not in capsys.readouterr().out


@pytest.mark.real_io
def test_human_tier_prints_no_note(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    commands = _ready(tmp_path, "human", adr=True)

    assert _added_label(commands) == "review:human"
    assert "docs/adr/" not in capsys.readouterr().out


@pytest.mark.real_adr_check
@pytest.mark.parametrize(
    ("paths", "expected"),
    [("a.py\ndocs/adr/0001-x.md", True), ("a.py\ndocs/other.md", False), ("", False)],
)
def test_touches_adr_reads_the_pr_file_list(
    tmp_path: Path, paths: str, expected: bool
) -> None:
    with patch_contribute("_run_with_retries", return_value=paths) as run:
        assert touches_adr(tmp_path, "octo", "widgets", 7) is expected

    assert run.call_args.args[0] == [
        "gh", "api", "repos/octo/widgets/pulls/7/files", "--paginate",
        "--jq", ".[].filename",
    ]  # fmt: skip


@pytest.mark.real_io
def test_adr_change_posts_the_human_tier_status(tmp_path: Path) -> None:
    with patch_contribute("post_review_tier") as post:
        _ready(tmp_path, "agent", adr=True)

    assert post.call_args.args[-1] == "human"
