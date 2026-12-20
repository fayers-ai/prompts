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

REAL_TAGGERS = enforce.run_taggers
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
    monkeypatch.setattr(
        enforce,
        "run_taggers",
        lambda *_a: enforce.Tags(frozenset({"Breaks feature"}), 50, frozenset()),
    )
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


def test_checked_duplicates_files_with_tagger_output(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    setup: list[fields.NewIssue],
) -> None:
    monkeypatch.setattr(enforce, "duplicates", lambda *_a: ["#3 x"])
    code = _run(
        monkeypatch,
        *ARGS,
        *("--body-file", "-", "--checked-duplicates", "--run-taggers"),
    )
    assert code in (0, None)
    assert setup[0].flags == frozenset({"Breaks feature"})
    assert setup[0].lines == 50
    out = capsys.readouterr().out
    assert "Status: Backlog" in out
    assert "scoring workflow" in out


def test_override_needs_a_reason(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    setup: list[fields.NewIssue],
) -> None:
    code = _run(
        monkeypatch,
        *ARGS,
        *("--body-file", "-", "--run-taggers", "--flag", "Costly"),
    )
    assert code == 1
    assert "--override-reason" in capsys.readouterr().err
    assert setup == []


def test_override_with_reason_prints_both_sets(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    setup: list[fields.NewIssue],
) -> None:
    code = _run(
        monkeypatch,
        *ARGS,
        *("--body-file", "-", "--run-taggers", "--flag", "Costly"),
        *("--override-reason", "seen it"),
    )
    assert code in (0, None)
    assert setup[0].flags == frozenset({"Costly"})
    assert setup[0].lines == 50
    out = capsys.readouterr().out
    assert "tagger:" in out
    assert "override:" in out


def test_tagger_failure_fails_closed(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    setup: list[fields.NewIssue],
) -> None:
    def fail(*_a: object) -> enforce.Tags:
        raise enforce.TaggerError("no model")

    monkeypatch.setattr(enforce, "run_taggers", fail)
    assert _run(monkeypatch, *ARGS, "--body-file", "-", "--run-taggers") == 1
    assert "no model" in capsys.readouterr().err
    assert setup == []


def test_default_refuses_without_flags_and_never_runs_taggers(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    setup: list[fields.NewIssue],
) -> None:
    def spawned(*_a: object) -> enforce.Tags:
        raise AssertionError("taggers must not run")

    monkeypatch.setattr(enforce, "run_taggers", spawned)
    assert _run(monkeypatch, *ARGS, "--body-file", "-") == 1
    err = capsys.readouterr().err
    assert "priority-tagger.md" in err
    assert "effort-tagger.md" in err
    assert "--run-taggers" in err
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


def test_ask_runs_with_minimal_context(monkeypatch: pytest.MonkeyPatch) -> None:
    from llm_prompts.benchmark.agents import AGENTS
    from llm_prompts.benchmark.scenarios.checks.judge import judge_harness

    argv = AGENTS[judge_harness("auto")].judge_argv("x")
    assert "--system-prompt" in argv
    assert {"--no-session-persistence", "--no-session"} & set(argv)


def test_keywords_drop_stop_words() -> None:
    assert enforce.keywords("Stop the crash on start") == ["stop", "crash", "start"]


def test_run_taggers_parses_replies(monkeypatch: pytest.MonkeyPatch) -> None:
    replies = iter(['["Costly"]', 'ok {"lines": 200, "effort_flags": ["Agent only"]}'])
    monkeypatch.setattr(enforce, "_ask", lambda _prompt: next(replies))
    tags = REAL_TAGGERS("T", "B")
    assert tags == enforce.Tags(frozenset({"Costly"}), 200, frozenset({"Agent only"}))


def test_run_taggers_rejects_unknown_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(enforce, "_ask", lambda _prompt: '["Nope"]')
    with pytest.raises(enforce.TaggerError):
        REAL_TAGGERS("T", "B")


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
        *("--body-file", "-", "--run-taggers", "--parent", "3"),
    )
    assert code in (0, None)
    assert ({"i": "I", "s": "B"} in calls) == (not set_status)
    assert ("Status: Backlog" in capsys.readouterr().out) == bool(printed)
    assert posted == [
        ("POST", "/repos/fayers-ai/prompts/issues/3/sub_issues", {"sub_issue_id": 99})
    ]


def test_ask_uses_the_cheap_model(monkeypatch: pytest.MonkeyPatch) -> None:
    import subprocess
    from types import SimpleNamespace

    from llm_prompts.benchmark.agents import AGENTS

    seen: list[str] = []
    agent = SimpleNamespace(
        user_model="cheap",
        judge_model="costly",
        judge_argv=lambda _p: ["agent"],
        judge_env=lambda model, _t: {"M": model},
        parse=lambda _lines, _t: SimpleNamespace(error="", final_text="[]"),
    )

    def run(argv: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        seen.append(argv[-1])
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr("shutil.which", lambda _n: "/bin/x")
    agents = dict.fromkeys(AGENTS, agent)
    monkeypatch.setattr("llm_prompts.benchmark.agents.AGENTS", agents)
    monkeypatch.setattr(subprocess, "run", run)
    assert enforce._ask("p") == "[]"
    assert seen == ["cheap"]


def test_ask_fails_closed_without_an_agent(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("shutil.which", lambda _n: None)
    with pytest.raises(enforce.TaggerError, match="on PATH"):
        enforce._ask("p")
