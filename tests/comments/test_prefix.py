"""Tests for the comment prefix the ArtifactText guard adds."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

import pytest

from llm_prompts.guards.artifact_text import ArtifactText

if TYPE_CHECKING:
    from pathlib import Path

    from cline_hooks.core.plugin import HookResult

PREFIX = "[bot] "
QUERY = (
    "gh api graphql -f query='mutation($id:ID!,$body:String!){addComment("
    "input:{subjectId:$id,body:$body}){clientMutationId}}' -f id=I_kwDOAbcdefgh"
)

pytestmark = pytest.mark.usefixtures("prefix_on")


@pytest.fixture
def prefix_on(monkeypatch: pytest.MonkeyPatch) -> None:
    """Turn the guards on and set the prefix for the repos under github.com/acme."""
    monkeypatch.setenv("PI_CODING_AGENT", "1")
    monkeypatch.setattr(
        "llm_prompts.guards.comments.prefix.configured", lambda _name: PREFIX
    )
    monkeypatch.setattr(
        "llm_prompts.guards.comments.prefix.configured_list",
        lambda _name: ["github.com/acme/*"],
    )
    monkeypatch.setattr(
        "llm_prompts.guards.comments.gh_repos._node_repo", lambda _id: "acme/web"
    )


def _guard(command: str, root: Path | str = "/work") -> HookResult | None:
    return ArtifactText().on_hook(
        "PreShell",
        logger=logging.getLogger("test"),
        command=command,
        workspace_roots=[str(root)],
    )


def _rewritten(command: str) -> str:
    result = _guard(command)
    assert result is not None
    assert result.updated_input is not None
    assert result.notes
    return str(result.updated_input["command"])


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        (
            'gh issue comment 3 -R acme/web --body "Looks fine"',
            "gh issue comment 3 -R acme/web --body '[bot] Looks fine'",
        ),
        (
            "gh pr comment 3 -R acme/web -b'Looks fine'",
            "gh pr comment 3 -R acme/web -b'[bot] Looks fine'",
        ),
        (
            "gh pr review 3 -R acme/web --approve --body=Fine",
            "gh pr review 3 -R acme/web --approve --body='[bot] Fine'",
        ),
        (
            "gh api -X POST repos/acme/web/pulls/3/comments -f body='Nit'",
            "gh api -X POST repos/acme/web/pulls/3/comments -f body='[bot] Nit'",
        ),
        (f"{QUERY} -f body=Nit", f"{QUERY} -f body='[bot] Nit'"),
    ],
)
def test_a_body_in_the_command_gets_the_prefix(command: str, expected: str) -> None:
    assert _rewritten(command) == expected


def test_a_heredoc_body_gets_the_prefix() -> None:
    command = "gh pr comment 3 -R acme/web --body-file - <<'EOF'\nLooks fine\nEOF"
    assert _rewritten(command) == command.replace("Looks", "[bot] Looks")


@pytest.mark.parametrize(
    "command",
    [
        "gh pr comment 3 -R acme/web --body '[bot] Fine'",
        "gh pr comment 3 -R other/web --body 'Fine'",
        "gh pr view 3 -R acme/web",
        "gh pr comment 3 -R acme/web --body-file - <<'EOF'\n[bot] Fine\nEOF",
    ],
)
def test_other_commands_are_unchanged(command: str) -> None:
    assert _guard(command) is None


def test_a_body_file_without_the_prefix_is_blocked(tmp_path: Path) -> None:
    (tmp_path / "c.md").write_text("Fine")
    result = _guard("gh pr comment 3 -R acme/web --body-file c.md", tmp_path)
    assert result is not None
    assert result.block
    assert PREFIX in result.block


def test_a_body_file_with_the_prefix_passes(tmp_path: Path) -> None:
    (tmp_path / "c.md").write_text(f"{PREFIX}Fine")
    assert _guard("gh pr comment 3 -R acme/web --body-file c.md", tmp_path) is None


def test_stdin_without_a_heredoc_is_blocked() -> None:
    result = _guard("echo Fine | gh pr comment 3 -R acme/web --body-file -")
    assert result is not None
    assert result.block
    assert PREFIX in result.block


def test_an_empty_prefix_leaves_commands_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("llm_prompts.guards.comments.prefix.configured", lambda _n: "")
    assert _guard("gh pr comment 3 -R acme/web --body Fine") is None


def test_a_body_the_shell_expands_is_blocked() -> None:
    result = _guard('gh pr comment 3 -R acme/web --body "Fine $USER"')
    assert result is not None
    assert result.block
    assert PREFIX in result.block


def test_a_field_file_without_the_prefix_is_blocked(tmp_path: Path) -> None:
    (tmp_path / "c.md").write_text("Fine")
    result = _guard(
        "gh api -X POST repos/acme/web/issues/3/comments -F body=@c.md", tmp_path
    )
    assert result is not None
    assert result.block
