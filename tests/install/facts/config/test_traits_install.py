"""Install adds the brevity line to agent variants whose model core marks yappy."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from fai_core import ModelTrait
from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
from fai_core.definitions.ai.frontends.pi import Pi
from fai_core.definitions.ai.models.claude.opus.v4_8 import ClaudeOpus48
from fai_core.definitions.ai.models.claude.opus.v5_5 import ClaudeOpus55
import pytest
from support.frontends import new_frontend

from llm_prompts.install import _expand_agent_variants
from llm_prompts.render.template import substitute_variables
from llm_prompts.size.collection import _agent_bytes
from llm_prompts.size.guard import check_source
from llm_prompts.size.limits import NO_LAZY_CONTINUATIONS, NO_LONG_LINES, PROMPT_LINT

if TYPE_CHECKING:
    from fai_core import Frontend

pytestmark = pytest.mark.real_prompts

_PROMPTS = Path(__file__).parents[4] / "src" / "llm_prompts" / "prompts"


def _brevity_line() -> str:
    source = _PROMPTS / "shared" / "includes" / "traits" / "yappy-brevity.md"
    return substitute_variables(
        source.read_text(encoding="utf-8"), {"AGENT": ClaudeCode.name}
    ).strip()


def _expand(
    tmp_path: Path, stem: str, model_value: str, frontend: type[Frontend]
) -> dict[str, str]:
    """Expand an opus variant template agent whose alias resolves to ``model_value``."""
    src = tmp_path / f"{stem}.md"
    src.write_text(
        f"---\nname: {stem}\ndescription: D\ngenerate_variants: opus-high\n---\n\nB.\n",
        encoding="utf-8",
    )
    return dict(_expand_agent_variants(src, lambda _: model_value, None, frontend.name))


@pytest.mark.parametrize(
    ("model_value", "marked_yappy", "expected"),
    [
        (ClaudeOpus48.id, None, 1),
        (ClaudeOpus48.long_context_id or ClaudeOpus48.id, None, 1),
        (ClaudeOpus55.id, None, 0),
        (ClaudeOpus55.id, ClaudeOpus55, 1),
        ("opus", None, 0),
        (f"us.anthropic.{ClaudeOpus48.id}-v1:0", None, 0),
    ],
)
def test_variant_ends_with_the_brevity_line_when_its_model_is_yappy(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    model_value: str,
    marked_yappy: type[ClaudeOpus55] | None,
    expected: int,
) -> None:
    if marked_yappy is not None:
        monkeypatch.setattr(
            marked_yappy, "traits", marked_yappy.traits | {ModelTrait.YAPPY}
        )

    generated = _expand(tmp_path, "scout", model_value, ClaudeCode)

    content = generated["scout-opus-high.md"].rstrip()
    assert content.count(_brevity_line()) == expected
    assert content.endswith(_brevity_line()) == bool(expected)


def test_switched_role_definition_holds_no_brevity_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    copy = new_frontend(monkeypatch, Pi)

    generated = _expand(tmp_path, "reasoner", ClaudeOpus48.id, copy)

    assert _brevity_line() not in generated["reasoner.md"]


def test_size_guard_counts_and_lints_the_brevity_line(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = _PROMPTS / "shared" / "agents" / "reasoner.md"

    def _measure(model_id: str) -> int:
        monkeypatch.setattr(
            "llm_prompts.install.agent.variants.catalogue",
            lambda: {ClaudeOpus48.id: model_id},
        )
        return _agent_bytes(_PROMPTS, [], ClaudeCode.name).total

    plain = _measure(ClaudeOpus55.id)
    yappy = _measure(ClaudeOpus48.id)
    result = check_source(
        source, source.read_text(encoding="utf-8"), (ClaudeCode.name,)
    )

    assert yappy - plain >= len(_brevity_line().encode())
    line_checks = {PROMPT_LINT, NO_LONG_LINES, NO_LAZY_CONTINUATIONS}
    assert [v for v in result.violations if v.metric in line_checks] == []
