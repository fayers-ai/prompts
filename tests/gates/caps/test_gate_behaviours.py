"""Tests that behaviour text gates on the fai feature that gives the behaviour."""

from __future__ import annotations

from typing import TYPE_CHECKING

from fai_core import Capability, FrontendCapability
from fai_core.definitions.ai.frontends.pi import Pi
import pytest
from support.frontends import new_frontend, render_text
from support.frontends.features_stub import features_stub
from support.frontends.pi_copy import (
    assert_copy_renders_as_pi,
    shared_source as _source,
)

if TYPE_CHECKING:
    from collections.abc import Iterable

_AFK = "skills/afk/SKILL.md"
_GIT_COMMITS = "rules/git-commits.md"
_MAIN_REPLIES = "rules/main-replies.md"
_CODE_MODE = "includes/codemode-common.md"
_SHELL = "rules/coding-shell.md"
_SOURCES = (_AFK, _GIT_COMMITS, _MAIN_REPLIES, _CODE_MODE, _SHELL)
_WITH_BUNDLES = Pi.capabilities | {FrontendCapability.ROLE_BUNDLES}
_NO_BUNDLES = Pi.capabilities - {FrontendCapability.ROLE_BUNDLES}

pytestmark = pytest.mark.real_prompts


def _render(
    monkeypatch: pytest.MonkeyPatch,
    relative: str,
    capabilities: frozenset[Capability],
    features: Iterable[str] = (),
) -> str:
    """Render a source for a Pi copy with these capabilities and fai features."""
    frontend = new_frontend(monkeypatch, Pi, capabilities=capabilities)
    return render_text(_source(relative), frontend, features_stub(features=features))


def test_frontend_copying_pi_renders_pi_text(monkeypatch: pytest.MonkeyPatch) -> None:
    assert_copy_renders_as_pi(monkeypatch, _SOURCES)


def test_role_bundles_without_afk_limits_renders_no_afk_limit_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    text = _render(monkeypatch, _AFK, _WITH_BUNDLES)
    assert "`limit_factor` under `[afk]`" not in text


def test_afk_limits_without_role_bundles_scales_the_review_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    text = _render(monkeypatch, _GIT_COMMITS, _NO_BUNDLES, ["afk-limits"])
    assert "scales that limit by `limit_factor` under `[afk]`" in text


@pytest.mark.parametrize("has_reply_ids", [False, True])
def test_reply_opening_follows_the_reply_ids_feature(
    monkeypatch: pytest.MonkeyPatch, *, has_reply_ids: bool
) -> None:
    capabilities = _NO_BUNDLES if has_reply_ids else _WITH_BUNDLES
    features = ["reply-ids"] if has_reply_ids else []
    text = _render(monkeypatch, _MAIN_REPLIES, capabilities, features)
    assert ("MUST open with `> #uN` alone on its own line" in text) is has_reply_ids
    assert ("MUST open with a one-line `> ` quote" in text) is not has_reply_ids
    if not has_reply_ids:
        assert "`> #uN`" not in text


def test_role_bundles_without_mcp_error_rejects_omits_the_is_error_line(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    text = _render(monkeypatch, _CODE_MODE, _WITH_BUNDLES)
    assert "An MCP result with `isError` rejects too." not in text


def test_session_tmpdir_without_role_bundles_allows_tmpdir(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    text = _render(monkeypatch, _SHELL, _NO_BUNDLES, ["session-tmpdir"])
    assert "or under `$TMPDIR`" in text
