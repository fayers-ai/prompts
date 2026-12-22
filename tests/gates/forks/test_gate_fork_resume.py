"""Tests that the fork_resume text gates on the fai tool, not on ROLE_BUNDLES."""

from __future__ import annotations

from typing import TYPE_CHECKING

from fai_core import FrontendCapability
from fai_core.definitions.ai.frontends.pi import Pi
import pytest
from support.frontends import new_frontend, render_text
from support.frontends.features_stub import features_stub
from support.frontends.pi_copy import (
    assert_copy_renders_as_pi,
    shared_source as _source,
)

if TYPE_CHECKING:
    from fai_core import Frontend

_SCOPE = (
    "skills/lead/SKILL.md",
    "skills/pr-review/review-loop.md",
    "skills/eagle-vision/SKILL.md",
    "agents/worker.md",
)
_RE_REVIEW = "MUST `fork_resume` the PR's last reviewer"


def _without_role_bundles(monkeypatch: pytest.MonkeyPatch) -> type[Frontend]:
    capabilities = Pi.capabilities - {FrontendCapability.ROLE_BUNDLES}
    return new_frontend(monkeypatch, Pi, capabilities=capabilities)


def _after_reset(frontend: type[Frontend], features: object) -> str:
    """Return the eagle-vision bullet text that follows `focus.py reset`."""
    text = render_text(_source("skills/eagle-vision/SKILL.md"), frontend, features)
    return text.split("focus.py reset <dir> <node>", 1)[1].split("\n- ", 1)[0]


@pytest.mark.real_prompts
def test_frontend_copied_from_pi_renders_the_scope_files_as_pi(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert_copy_renders_as_pi(monkeypatch, _SCOPE)


def test_role_bundles_without_fork_resume_drops_the_reviewer_resume_rule() -> None:
    source = _source("skills/pr-review/review-loop.md")
    assert _RE_REVIEW not in render_text(source, Pi, features_stub())


def test_fork_resume_alone_gives_the_reviewer_resume_rule(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    frontend = _without_role_bundles(monkeypatch)
    source = _source("skills/pr-review/review-loop.md")
    text = render_text(source, frontend, features_stub(["fork_resume"]))
    assert _RE_REVIEW in text


def test_fork_from_param_makes_eagle_vision_resume_the_fork_after_a_reset(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    frontend = _without_role_bundles(monkeypatch)
    features = features_stub([("fork", None, ("from",)), "fork_resume"])
    text = _after_reset(frontend, features)
    assert "`fork_resume` the fork" in text


def test_no_fork_from_param_makes_eagle_vision_rerun_with_resume() -> None:
    assert "`resume: true`" in _after_reset(Pi, features_stub())


def test_no_fork_resume_leaves_lead_without_the_owner_resume_step() -> None:
    features = features_stub(features=["work-pr-events"])
    text = render_text(_source("skills/lead/SKILL.md"), Pi, features)
    assert "`fork_resume` the owner that replied" not in text
