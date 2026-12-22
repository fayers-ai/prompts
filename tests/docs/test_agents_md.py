"""AGENTS.md describes the render globals, load_when items and frontmatter keys."""

from __future__ import annotations

from pathlib import Path
import re

from llm_prompts import frontends

ROOT = Path(__file__).resolve().parent.parent.parent
TEXT = (ROOT / "AGENTS.md").read_text(encoding="utf-8")


def _section(heading: str) -> str:
    _, found, rest = TEXT.partition(f"\n{heading}\n")
    assert found, f"AGENTS.md has no {heading!r} heading"
    return re.split(r"^##+ ", rest, maxsplit=1, flags=re.MULTILINE)[0]


def _lines_with(section: str, needle: str) -> str:
    hits = [line for line in section.splitlines() if needle in line]
    assert hits, f"no line holds {needle!r}"
    return "\n".join(hits)


def test_templates_paragraph_names_the_fai_render_globals() -> None:
    paragraph = _lines_with(TEXT, "Shared files are Jinja2 templates")

    names = (
        "has_fai_tool",
        "has_fai_command",
        "has_fai_feature",
        "has_tool_role",
        "tool_name",
    )
    assert [name for name in names if name not in paragraph] == []


def test_removed_render_globals_and_variable_files_are_gone() -> None:
    removed = (
        "has_work_tool",
        "has_tool(CompactNow)",
        "guards_active",
        "vars.json",
        "RULE_FILES",
        "if AGENT ==",
    )

    assert [name for name in removed if name in TEXT] == []


def test_frontmatter_section_names_no_frontend_keys() -> None:
    section = _section("### Frontmatter")
    prefixes = [f"{name.replace('-', '_')}_" for name in frontends.names()]
    keys = "|".join(map(re.escape, prefixes))

    found = re.findall(
        rf"\b(?:{keys})(?:paths|load_when|file_match)\w*"
        r"|\w*_load_when|`(?:exclude_)?targets\b",
        section,
    )

    assert found == []


def test_frontmatter_section_documents_the_generic_keys() -> None:
    section = _section("### Frontmatter")

    any_of = _lines_with(section, "any:")
    assert "has:" in any_of
    assert "tool-role:" in any_of
    assert "has:<" in section
    assert "tool-role:<" in section
    assert "model" in _lines_with(section, "extra_variants")
    for key in ("inclusion", "install_paths", "dialect"):
        assert key in section
    assert "skip" in _lines_with(section, "session_fallback")
    assert re.search(r"session_fallback: install|`install`", section)


def test_build_section_describes_the_new_frontend_uat_flow() -> None:
    line = _lines_with(_section("## Build and test"), "`just uat-frontend`")

    assert "tests/uat/frontend/copy_core.py" in line
    assert "copy of pi" in line
