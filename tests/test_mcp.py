"""Tests for MCP tool exclusion."""

from __future__ import annotations

from http.client import IncompleteRead
from typing import TYPE_CHECKING, Any
from unittest.mock import patch
from urllib.error import URLError

import pytest

from llm_prompts.install import _write_codex_review_profile
from llm_prompts.render import mcp

if TYPE_CHECKING:
    from pathlib import Path

URL = "http://mcp.test/mcp"


@pytest.mark.parametrize(
    ("failures", "excluded", "warns"), [(1, "put", False), (2, "*", True)]
)
def test_excluded_tools_retries_a_truncated_read_once(
    monkeypatch: pytest.MonkeyPatch, failures: int, excluded: str, warns: bool
) -> None:
    calls = 0

    def flaky_tools(url: str) -> list[dict[str, Any]]:
        nonlocal calls
        calls += 1
        if calls <= failures:
            raise IncompleteRead(b"")
        return [{"name": "put"}]

    warnings: list[str] = []
    monkeypatch.setattr(mcp, "_tools", flaky_tools)

    result = mcp._excluded_tools("m_x", {"url": URL}, mcp.PI_NAMING, warnings.append)

    assert result == (f"mcp__m_x__{excluded}",)
    assert bool(warnings) is warns


@pytest.mark.parametrize(("refusals", "excluded"), [(1, "put"), (2, "*")])
def test_excluded_tools_warns_only_for_a_server_that_is_up(
    monkeypatch: pytest.MonkeyPatch, refusals: int, excluded: str
) -> None:
    calls = 0

    def refused(url: str) -> list[dict[str, Any]]:
        nonlocal calls
        calls += 1
        if calls <= refusals:
            raise URLError(ConnectionRefusedError())
        return [{"name": "put"}]

    warnings: list[str] = []
    monkeypatch.setattr(mcp, "_tools", refused)

    result = mcp._excluded_tools("m_x", {"url": URL}, mcp.PI_NAMING, warnings.append)

    assert result == (f"mcp__m_x__{excluded}",)
    assert warnings == []


def test_server_with_auth_is_not_queried(monkeypatch: pytest.MonkeyPatch) -> None:
    queried: list[str] = []

    def tools(url: str) -> list[dict[str, Any]]:
        queried.append(url)
        return []

    monkeypatch.setattr(mcp, "_tools", tools)

    assert mcp.read_only_tools({"url": URL, "bearer_token_env_var": "TOKEN"}) == []
    assert queried == []


def test_review_profile_disables_a_stopped_server_without_warning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refused(url: str) -> list[dict[str, Any]]:
        raise URLError(ConnectionRefusedError())

    (tmp_path / "config.toml").write_text(f'[mcp_servers.memory]\nurl = "{URL}"\n')
    monkeypatch.setattr(mcp, "_tools", refused)

    with patch("llm_prompts.install.log") as log:
        profile = _write_codex_review_profile(tmp_path, "review", {"memory"})

    assert profile is not None
    assert "enabled = false" in profile.read_text()
    log.assert_not_called()
