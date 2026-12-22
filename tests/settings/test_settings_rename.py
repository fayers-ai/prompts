"""The four frontend-named settings moved to neutral names and read old keys."""

from __future__ import annotations

from pathlib import Path
import re

import pytest

from llm_prompts.config.settings import (
    DEPRECATED_ALIASES,
    SECTIONS,
    SETTINGS,
    configured,
)

ROOT = Path(__file__).resolve().parents[2]

# old table.key -> (non-default value, TOML text of that value, default)
OLD = {
    "pi.claude_plugin_skills": (False, "false", True),
    "pi.collapse_turns": (True, "true", False),
    "claude.mods": (False, "false", True),
    "claude.code_mode": (True, "true", False),
}
OLD_TABLES = {old.split(".")[0] for old in OLD}
NEW = {old: new for new, old in DEPRECATED_ALIASES.items() if old in OLD}


def _write_config(config_dir: Path, text: str) -> None:
    (config_dir / "config.toml").write_text(text, encoding="utf-8")


def _toml(name: str, text: str) -> str:
    table, key = name.split(".")
    return f"[{table}]\n{key} = {text}\n"


def test_every_moved_setting_has_a_neutral_name() -> None:
    assert sorted(NEW) == sorted(OLD)
    assert {name.split(".")[0] for name in NEW.values()}.isdisjoint(OLD_TABLES)


@pytest.mark.parametrize("old", sorted(OLD))
def test_an_old_key_alone_still_gives_its_value(
    isolated_config_dir: Path, old: str
) -> None:
    value, text, _ = OLD[old]
    _write_config(isolated_config_dir, _toml(old, text))

    assert configured(NEW[old]) is value


@pytest.mark.parametrize("old", sorted(OLD))
def test_the_new_key_wins_over_the_old_key(isolated_config_dir: Path, old: str) -> None:
    _, text, default = OLD[old]
    _write_config(
        isolated_config_dir,
        _toml(old, text) + _toml(NEW[old], str(default).lower()),
    )

    assert configured(NEW[old]) is default


@pytest.mark.parametrize("old", sorted(OLD))
def test_neither_key_gives_the_old_default(isolated_config_dir: Path, old: str) -> None:
    _write_config(isolated_config_dir, "")

    assert configured(NEW[old]) is OLD[old][2]


def test_no_setting_sits_in_a_frontend_named_table() -> None:
    assert {setting.table for setting in SETTINGS}.isdisjoint(OLD_TABLES)


def test_each_settings_table_is_in_exactly_one_section_and_no_other_is() -> None:
    tables = {setting.table for setting in SETTINGS}
    listed = [
        table
        for title, section in SECTIONS.items()
        if title != "Memory"
        for table in section
    ]

    assert sorted(listed) == sorted(tables)


def _files(folder: str) -> list[Path]:
    return [
        path
        for path in (ROOT / folder).rglob("*")
        if path.is_file()
        and path.suffix in {".py", ".md", ".toml", ".ts", ".json", ".j2"}
        and "node_modules" not in path.parts
        and "__pycache__" not in path.parts
    ]


def test_old_names_appear_only_in_the_alias_map_and_the_fallback_tests() -> None:
    allowed = {
        ROOT / "src/llm_prompts/config/settings.py",
        Path(__file__).resolve(),
    }
    hits = [
        f"{path.relative_to(ROOT)}: {old}"
        for folder in ("src", "tests", "docs")
        for path in _files(folder)
        if path not in allowed
        for old in OLD
        if old in path.read_text("utf-8", errors="ignore")
    ]

    assert hits == []


def test_no_toml_text_outside_the_fallback_tests_uses_an_old_table_and_key() -> None:
    patterns = [
        re.compile(rf"\[{table}\][^\[]*?\b{key}\s*=")
        for table, key in (old.split(".") for old in OLD)
    ]
    hits = [
        str(path.relative_to(ROOT))
        for folder in ("tests", "docs")
        for path in _files(folder)
        if path != Path(__file__).resolve()
        for text in [path.read_text("utf-8", errors="ignore").replace("\\n", "\n")]
        if any(pattern.search(text) for pattern in patterns)
    ]

    assert hits == []
