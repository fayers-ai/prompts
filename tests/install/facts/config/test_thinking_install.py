"""Install turns thinking off from core's thinking control, not a frontend name."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from fai_core import FrontendCapability
from fai_core.definitions.ai.frontends.codex import Codex
from fai_core.definitions.ai.frontends.pi import Pi
import pytest
from support.frontends import new_frontend
from test_install_pi import _install

from llm_prompts.install import _expand_agent_variants
from llm_prompts.render.template import parse_frontmatter

if TYPE_CHECKING:
    from pathlib import Path

    from fai_core import Frontend

_NO_THINKING_CONTROL = Pi.capabilities - {FrontendCapability.THINKING_CONTROL}


def _expand(
    tmp_path: Path, stem: str, variants: str, frontend: type[Frontend]
) -> dict[str, str]:
    """Expand a variant template agent named ``stem`` for ``frontend``."""
    src = tmp_path / f"{stem}.md"
    src.write_text(
        f"---\nname: {stem}\ndescription: D\n"
        f"generate_variants: {variants}\n---\n\nB.\n",
        encoding="utf-8",
    )
    return dict(_expand_agent_variants(src, lambda alias: alias, None, frontend.name))


@pytest.mark.parametrize(
    ("facts", "variant", "expected"),
    [
        ((Pi, {}), "haiku-high", ("off", "[haiku, thinking off]")),
        ((Codex, {}), "haiku-high", ("high", "[haiku, high effort]")),
        (
            (Pi, {"capabilities": _NO_THINKING_CONTROL}),
            "haiku-high",
            ("high", "[haiku, high effort]"),
        ),
        ((Pi, {}), "sonnet-low", ("low", "[sonnet, low effort]")),
    ],
)
def test_variant_thinking_follows_the_frontend_capability_and_model_trait(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    facts: tuple[type[Frontend], dict[str, object]],
    variant: str,
    expected: tuple[str, str],
) -> None:
    like, overrides = facts
    copy = new_frontend(monkeypatch, like, **overrides)

    generated = _expand(tmp_path, "scout", variant, copy)

    effort, suffix = expected
    _, frontmatter = parse_frontmatter(generated[f"scout-{variant}.md"])
    assert frontmatter["effort"] == effort
    assert frontmatter["description"].endswith(suffix)


def test_switched_role_description_marks_thinking_off_for_a_pi_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    copy = new_frontend(monkeypatch, Pi)

    generated = _expand(tmp_path, "worker", "haiku-low,sonnet-low,sonnet-high", copy)

    _, frontmatter = parse_frontmatter(generated["worker.md"])
    assert "haiku low (thinking off), sonnet low/high" in frontmatter["description"]


@pytest.mark.usefixtures("core_tree")
def test_role_variants_keep_thinking_on_without_thinking_control(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("PI_CODING_AGENT_DIR", raising=False)
    monkeypatch.setattr(Pi, "capabilities", _NO_THINKING_CONTROL)
    home = tmp_path / "home"

    _install(home, tmp_path / "installed.json")

    variants = json.loads(
        (home / Pi.base_path / "agent-role-variants.json").read_text(encoding="utf-8")
    )
    assert variants["worker"]["haiku"]["efforts"]["low"] == "low"
