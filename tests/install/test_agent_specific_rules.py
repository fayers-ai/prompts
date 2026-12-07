from pathlib import Path

import pytest

from llm_prompts.install import _install_linked, _linked_content

_PROMPTS = Path(__file__).parents[2] / "src/llm_prompts/prompts"


@pytest.mark.real_prompts
@pytest.mark.parametrize(
    "src",
    sorted(p for p in _PROMPTS.glob("*/rules/*.md") if p.parts[-3] != "shared"),
    ids=lambda p: f"{p.parts[-3]}/{p.name}",
)
def test_installed_agent_specific_rule_has_no_template_syntax(src: Path) -> None:
    content = _linked_content(src, src.parents[1] / "vars.json")

    assert "{%" not in content
    assert "{{" not in content


def test_install_linked_logs_a_render_failure_and_writes_nothing(
    tmp_path: Path,
) -> None:
    src = tmp_path / "rule.md"
    src.write_text('{% include "missing.md" %}\n', encoding="utf-8")
    vars_path = tmp_path / "vars.json"
    vars_path.write_text("{}", encoding="utf-8")
    dest = tmp_path / "dest" / "rule.md"

    _install_linked(src, dest, vars_path, "rules/rule.md")

    assert not dest.exists()
