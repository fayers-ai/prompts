"""Tests for the ``issue create`` and ``issue score`` commands."""

from __future__ import annotations

import io
import subprocess
import sys
from typing import TYPE_CHECKING, Any

from conftest import run_capturing_exit
import pytest

from llm_prompts.cli import main
from llm_prompts.issues import fields
from llm_prompts.issues.remote import batch, enforce
from llm_prompts.issues.remote.plan import dates_only
from llm_prompts.issues.score import Facts, Score, score
from llm_prompts.tools.repos import normalize_repo

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.usefixtures("priority_fields")


def _run(monkeypatch: pytest.MonkeyPatch, *args: str) -> int | str | None:
    monkeypatch.setattr(sys, "argv", ["fai-prompts", "issue", *args])
    return run_capturing_exit(main)


@pytest.fixture
def owners(isolated_config_dir: Path) -> None:
    (isolated_config_dir / "config.toml").write_text(
        '[work]\nown_repos = ["github.com/fayers-ai/*"]\n', encoding="utf-8"
    )


@pytest.fixture
def priority_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(fields, "has_priority_fields", lambda owner: True)


@pytest.fixture
def created(monkeypatch: pytest.MonkeyPatch) -> list[tuple[Any, ...]]:
    calls: list[tuple[Any, ...]] = []

    def create_issue(repo: str, issue: fields.NewIssue) -> str:
        calls.append((repo, issue))
        return "https://github.com/fayers-ai/prompts/issues/7"

    monkeypatch.setattr(fields, "create_issue", create_issue)
    monkeypatch.setattr(enforce, "duplicates", lambda *_args: [])
    monkeypatch.setattr(enforce, "finish", lambda *_args: "Backlog")
    return calls


EFFORT = ["--lines", "10", "--no-effort-flags"]


@pytest.mark.usefixtures("owners")
def test_issue_create_prints_the_score_then_the_url(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    created: list[tuple[Any, ...]],
) -> None:
    monkeypatch.setattr(sys, "stdin", io.StringIO("Body"))
    code = _run(
        monkeypatch,
        *("create", "-R", "fayers-ai/prompts", "--title", "T", "--body-file", "-"),
        *("--flag", "Costly", "--flag", "Every session", "--label", "bug"),
        *("--lines", "250", "--effort-flag", "Agent only"),
    )
    assert code in (0, None)
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "https://github.com/fayers-ai/prompts/issues/7"
    assert not any(line.startswith(("Priority:", "Effort:")) for line in lines)
    assert "scoring workflow" in lines[1]
    assert lines[-1] == "Status: Backlog"
    assert created == [
        (
            "fayers-ai/prompts",
            fields.NewIssue(
                "T",
                "Body",
                None,
                ["bug"],
                frozenset({"Costly", "Every session"}),
                None,
                250,
                frozenset({"Agent only"}),
            ),
        )
    ]


FAI_FORMS = [
    "github.com/fayers-ai/prompts",
    "https://github.com/fayers-ai/prompts",
    "fayers-ai/prompts.git",
    "https://github.com/fayers-ai/prompts.git/",
    "fayers-ai/Prompts",
    "fayers-ai/.github",
    "GitHub.com/fayers-ai/prompts",
    "HTTPS://www.GitHub.com/fayers-ai/prompts",
    "fayers-ai/prompts.GIT",
]


@pytest.mark.usefixtures("owners")
@pytest.mark.parametrize("repo", FAI_FORMS)
def test_issue_create_accepts_other_forms_of_a_fai_repo(
    monkeypatch: pytest.MonkeyPatch,
    created: list[tuple[Any, ...]],
    repo: str,
) -> None:
    monkeypatch.setattr(sys, "stdin", io.StringIO("Body"))
    _run(
        monkeypatch,
        *("create", "-R", repo, "--title", "T", "--body-file", "-"),
        *("--no-flags", *EFFORT),
    )
    assert [call[0].lower() for call in created] == [normalize_repo(repo).lower()]


@pytest.mark.usefixtures("owners")
@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        (["-R", "other/app", "--no-flags", *EFFORT], "only for the fai repos"),
        (["-R", "fayers-ai/other", "--no-flags", *EFFORT], "only for the fai repos"),
        (["-R", "fayers-ai/prompts", "--flag", "Every session", *EFFORT], "kind flag"),
    ],
)
def test_issue_create_rejects_bad_input_before_any_write(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    created: list[tuple[Any, ...]],
    arguments: list[str],
    message: str,
) -> None:
    monkeypatch.setattr(sys, "stdin", io.StringIO("Body"))
    code = _run(monkeypatch, "create", "--title", "T", "--body-file", "-", *arguments)
    assert code == 1
    assert message in capsys.readouterr().err
    assert created == []


@pytest.mark.usefixtures("owners", "created")
def test_issue_create_without_flags_refuses(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "stdin", io.StringIO("Body"))
    code = _run(
        monkeypatch,
        *("create", "-R", "fayers-ai/prompts", "--title", "T", "--body-file", "-"),
    )
    assert code == 1
    assert "No tagger flags" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("options", "expected", "effort"),
    [
        (
            ["--flag", "Harm", "--times-seen", "3"],
            (frozenset({"Harm"}), 3),
            (None, None),
        ),
        (["--no-flags"], (frozenset(), None), (None, None)),
        ([], (None, None), (None, None)),
        (
            ["--lines", "9", "--effort-flag", "Design first"],
            (None, None),
            (9, frozenset({"Design first"})),
        ),
        (["--no-effort-flags"], (None, None), (None, frozenset())),
    ],
)
def test_issue_score_passes_given_flags_and_prints_the_score(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    options: list[str],
    expected: tuple[frozenset[str] | None, int | None],
    effort: tuple[int | None, frozenset[str] | None],
) -> None:
    seen: list[tuple[Any, ...]] = []

    def rescore(*args: Any) -> Score:
        seen.append(args)
        return score(Facts(frozenset({"Costly"}), effort="Medium"))

    monkeypatch.setattr(fields, "rescore", rescore)
    code = _run(monkeypatch, "score", "-R", "acme/app", "9", *options)
    assert code in (0, None)
    assert seen == [("acme/app", 9, *expected, fields.EffortInputs(*effort))]
    assert capsys.readouterr().out == "#9 score=36.2 band=Medium\n"


def test_issue_score_reports_a_field_error_and_exits_one(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def rescore(*args: Any) -> Score:
        raise fields.FieldError("acme has no issue field `Times seen`")

    monkeypatch.setattr(fields, "rescore", rescore)
    code = _run(monkeypatch, "score", "-R", "acme/app", "9")
    assert code == 1
    assert capsys.readouterr().err == "issue: acme has no issue field `Times seen`\n"


def test_issue_score_write_runs_the_batch_over_every_repo(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[tuple[Any, ...]] = []

    def run(*args: Any, **kwargs: Any) -> list[str]:
        seen.append((args, kwargs))
        return []

    monkeypatch.setattr(batch, "run", run)
    code = _run(
        monkeypatch, "score", "--repo", "a/b", "--repo", "c/d", "--write", "--dates"
    )
    assert code in (0, None)
    assert seen[0][0][:3] == (["a/b", "c/d"], True, True)


def test_issue_score_dates_only_plans_the_dates_without_scoring(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    seen: list[list[str]] = []

    def plan(repos: list[str]) -> list[str]:
        seen.append(repos)
        return ["a/b#1 dates"]

    def scored(*args: Any, **kwargs: Any) -> list[str]:
        raise AssertionError("scored the issues")

    monkeypatch.setattr(dates_only, "run", plan)
    monkeypatch.setattr(batch, "run", scored)
    code = _run(
        monkeypatch, "score", "-R", "a/b", "-R", "c/d", "--write", "--dates-only"
    )
    assert code in (0, None)
    assert seen == [["a/b", "c/d"]]
    assert "a/b#1 dates" in capsys.readouterr().out


@pytest.mark.parametrize(
    "extra",
    [
        ["--dates-only"],
        ["--write", "--dates-only", "--dates"],
        ["--write", "--dates-only", "7"],
    ],
)
def test_issue_score_dates_only_rejects_a_mix_it_cannot_honour(
    monkeypatch: pytest.MonkeyPatch, extra: list[str]
) -> None:
    monkeypatch.setattr(dates_only, "run", lambda repos: [])
    code = _run(monkeypatch, "score", "-R", "a/b", *extra)
    assert code == 1


def test_issue_score_prints_the_github_error_of_a_failed_call(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def rescore(*args: Any) -> Score:
        raise subprocess.CalledProcessError(
            1, ["POST", "/graphql"], stderr="GraphQL: too many nodes"
        )

    monkeypatch.setattr(fields, "rescore", rescore)
    code = _run(monkeypatch, "score", "-R", "acme/app", "9")
    assert code == 1
    assert "GraphQL: too many nodes" in capsys.readouterr().err


def test_issue_score_skips_a_repo_whose_org_has_no_priority_fields(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def rescore(*args: Any) -> Score:
        raise AssertionError("scored a repo without Priority fields")

    monkeypatch.setattr(fields, "has_priority_fields", lambda owner: False)
    monkeypatch.setattr(fields, "rescore", rescore)
    code = _run(monkeypatch, "score", "-R", "acme/app", "9")
    assert code in (0, None)
    assert "acme has no Priority issue fields: skipped" in capsys.readouterr().err


def test_issue_score_write_drops_repos_without_priority_fields(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[list[str]] = []

    def run(repos: list[str], *args: Any, **kwargs: Any) -> list[str]:
        seen.append(repos)
        return []

    monkeypatch.setattr(fields, "has_priority_fields", lambda owner: owner == "c")
    monkeypatch.setattr(batch, "run", run)
    code = _run(monkeypatch, "score", "--repo", "a/b", "--repo", "c/d", "--write")
    assert code in (0, None)
    assert seen == [["c/d"]]


def test_issue_preview_prints_the_table_and_writes_nothing(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    seen: list[list[str]] = []

    def preview(repos: list[str]) -> list[str]:
        seen.append(repos)
        return ["rows"]

    monkeypatch.setattr(batch, "preview", preview)
    monkeypatch.setattr(batch, "format_preview", lambda rows: ["a/b#1 priority=-->3.0"])
    monkeypatch.setattr(batch, "run", lambda *a, **k: pytest.fail("wrote"))
    code = _run(monkeypatch, "preview", "-R", "a/b", "-R", "c/d")
    assert code in (0, None)
    assert seen == [["a/b", "c/d"]]
    assert capsys.readouterr().out == "a/b#1 priority=-->3.0\n"


def test_issue_priority_prints_the_stored_score_of_each_issue_as_json(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(
        fields,
        "stored_priority_score",
        lambda repo, number: {7: 41.5, 8: None}[number],
    )
    code = _run(monkeypatch, "priority", "acme/app#7", "acme/app#8")
    assert code in (0, None)
    assert capsys.readouterr().out == '{"acme/app#7": 41.5, "acme/app#8": null}\n'


def test_issue_priority_prints_null_where_the_owner_has_no_priority_fields(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(fields, "has_priority_fields", lambda owner: False)
    code = _run(monkeypatch, "priority", "acme/app#7")
    assert code in (0, None)
    assert capsys.readouterr().out == '{"acme/app#7": null}\n'
