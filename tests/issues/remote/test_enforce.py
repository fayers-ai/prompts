"""Tests for the file-issue process that ``issue create`` enforces."""

from __future__ import annotations

import io
import sys
from typing import TYPE_CHECKING

from conftest import run_capturing_exit
import pytest

from llm_prompts.cli import main
from llm_prompts.github import api
from llm_prompts.issues import fields
from llm_prompts.issues.remote import enforce

REAL_FINISH = enforce.finish
if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.usefixtures("setup")
ARGS = ("create", "-R", "fayers-ai/prompts", "--title", "Stop the crash on start")


@pytest.fixture
def setup(
    monkeypatch: pytest.MonkeyPatch, isolated_config_dir: Path
) -> list[fields.NewIssue]:
    (isolated_config_dir / "config.toml").write_text(
        '[work]\nown_repos = ["github.com/fayers-ai/*"]\n', encoding="utf-8"
    )
    monkeypatch.setattr(fields, "has_priority_fields", lambda owner: True)
    monkeypatch.setattr(sys, "stdin", io.StringIO("Body"))
    made: list[fields.NewIssue] = []

    def create_issue(repo: str, issue: fields.NewIssue) -> str:
        made.append(issue)
        return "https://github.com/fayers-ai/prompts/issues/7"

    monkeypatch.setattr(fields, "create_issue", create_issue)
    monkeypatch.setattr(enforce, "duplicates", lambda *_a: [])
    monkeypatch.setattr(enforce, "finish", lambda *_a: "Backlog")
    return made


def _run(monkeypatch: pytest.MonkeyPatch, *args: str) -> int | str | None:
    monkeypatch.setattr(sys, "argv", ["fai-prompts", "issue", *args])
    return run_capturing_exit(main)


def test_duplicates_refuse_without_confirmation(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    setup: list[fields.NewIssue],
) -> None:
    monkeypatch.setattr(enforce, "duplicates", lambda *_a: ["#3 Crash on start"])
    assert _run(monkeypatch, *ARGS, "--body-file", "-") == 1
    captured = capsys.readouterr()
    assert "#3 Crash on start" in captured.out
    assert "--checked-duplicates" in captured.err
    assert setup == []


def test_checked_duplicates_files_the_issue(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    setup: list[fields.NewIssue],
) -> None:
    monkeypatch.setattr(enforce, "duplicates", lambda *_a: ["#3 x"])
    code = _run(
        monkeypatch,
        *ARGS,
        *("--body-file", "-", "--checked-duplicates", "--flag", "Breaks feature"),
        *("--no-effort-flags", "--lines", "50"),
    )
    assert code in (0, None)
    assert setup[0].flags == frozenset({"Breaks feature"})
    assert setup[0].lines == 50
    out = capsys.readouterr().out
    assert "Status: Backlog" in out
    assert "scoring workflow" in out


def test_default_refuses_without_flags(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    setup: list[fields.NewIssue],
) -> None:
    assert _run(monkeypatch, *ARGS, "--body-file", "-") == 1
    err = capsys.readouterr().err
    assert "priority-tagger.md" in err
    assert "effort-tagger.md" in err
    assert setup == []


def test_default_files_with_given_flags_and_no_reason(
    monkeypatch: pytest.MonkeyPatch,
    setup: list[fields.NewIssue],
) -> None:
    code = _run(
        monkeypatch,
        *ARGS,
        *("--body-file", "-", "--flag", "Costly", "--no-effort-flags"),
        *("--lines", "30"),
    )
    assert code in (0, None)
    assert setup[0].flags == frozenset({"Costly"})
    assert setup[0].lines == 30


def test_keywords_drop_stop_words() -> None:
    assert enforce.keywords("Stop the crash on start") == ["stop", "crash", "start"]


@pytest.mark.parametrize(
    ("set_status", "printed"), [(None, "Status: Backlog"), ({"name": "Backlog"}, "")]
)
def test_create_sets_a_status_only_where_none_is_set(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    set_status: dict[str, str] | None,
    printed: str,
) -> None:
    calls: list[object] = []

    def graphql(query: str, variables: dict[str, object]) -> dict[str, object]:
        calls.append(variables)
        if "planningStatuses" in query:
            nodes = [{"id": "T", "name": "Todo"}, {"id": "B", "name": "Backlog"}]
            return {"repository": {"planningStatuses": {"nodes": nodes}}}
        if "setIssueStatus" in query:
            return {}
        issue = {"id": "I", "databaseId": 99, "status": set_status}
        return {"repository": {"issue": issue}}

    posted: list[object] = []
    monkeypatch.setattr(enforce, "finish", REAL_FINISH)
    monkeypatch.setattr(api, "graphql", graphql)
    monkeypatch.setattr(api, "request", lambda *a: posted.append(a))
    code = _run(
        monkeypatch,
        *ARGS,
        *("--body-file", "-", "--no-flags", "--no-effort-flags", "--parent", "3"),
    )
    assert code in (0, None)
    assert ({"i": "I", "s": "B"} in calls) == (not set_status)
    assert ("Status: Backlog" in capsys.readouterr().out) == bool(printed)
    assert posted == [
        ("POST", "/repos/fayers-ai/prompts/issues/3/sub_issues", {"sub_issue_id": 99})
    ]
