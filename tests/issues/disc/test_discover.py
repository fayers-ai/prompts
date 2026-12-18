"""Tests for ``issue discover``."""

from __future__ import annotations

import json
import sys
from typing import TYPE_CHECKING, Any

from conftest import run_capturing_exit

from llm_prompts.cli import main
from llm_prompts.github import api
from llm_prompts.issues import discover

if TYPE_CHECKING:
    from pathlib import Path

    import pytest


def test_qualifiers_skip_other_hosts() -> None:
    patterns = ["github.com/acme/*", "https://github.com/acme/tool", "gitlab.com/x/*"]
    assert discover.qualifiers(patterns) == ["org:acme", "repo:acme/tool"]


def test_own_prs_drop_queued_prs(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[dict[str, Any]] = []

    def fake(_query: str, variables: dict[str, Any]) -> dict[str, Any]:
        seen.append(variables)
        node = {"repository": {"nameWithOwner": "acme/a"}, "title": "t"}
        return {
            "search": {
                "nodes": [
                    {**node, "number": 1, "url": "u1", "mergeQueueEntry": None},
                    {**node, "number": 2, "url": "u2", "mergeQueueEntry": {"id": "x"}},
                ]
            }
        }

    monkeypatch.setattr(api, "graphql", fake)
    monkeypatch.setattr(api, "login", lambda: "me")
    prs = discover.own_prs(["github.com/acme/*"])
    assert [pr["number"] for pr in prs] == [1]
    assert "author:me org:acme" in seen[0]["q"]


def test_command_prints_json(
    monkeypatch: pytest.MonkeyPatch,
    isolated_config_dir: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    (isolated_config_dir / "config.toml").write_text(
        '[work]\nown_repos = ["github.com/acme/*"]\n', encoding="utf-8"
    )
    monkeypatch.setattr(discover, "own_prs", lambda patterns: [{"number": 3}])
    monkeypatch.setattr(sys, "argv", ["fai-prompts", "issue", "discover", "--json"])
    assert run_capturing_exit(main) in (0, None)
    assert json.loads(capsys.readouterr().out) == {"prs": [{"number": 3}]}
