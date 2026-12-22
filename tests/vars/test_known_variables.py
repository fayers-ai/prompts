"""Which variables the template lint knows."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from llm_prompts.render.lint import run_lint

if TYPE_CHECKING:
    from pathlib import Path


def test_vars_json_keys_are_unknown(tmp_path: Path) -> None:
    for folder, name in {"shared": "ONLY_SHARED", "one": "ONLY_ONE"}.items():
        (tmp_path / folder).mkdir()
        (tmp_path / folder / "vars.json").write_text(
            json.dumps({name: "x"}), encoding="utf-8"
        )
    (tmp_path / "one" / "a.md").write_text(
        "{{ ONLY_ONE }} {{ ONLY_SHARED }}", encoding="utf-8"
    )
    assert run_lint(tmp_path, {}) == [
        "one/a.md: unknown variable ONLY_ONE",
        "one/a.md: unknown variable ONLY_SHARED",
    ]


def test_render_time_variables_are_known(tmp_path: Path) -> None:
    (tmp_path / "a.md").write_text(
        "{{ AGENT }} {{ frontend }} {{ SKILL_DIR }}", encoding="utf-8"
    )
    assert run_lint(tmp_path, {}) == []
