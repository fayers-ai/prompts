"""``work.afk_max_in_flight`` goes: the AFK ask limit is derived."""

from __future__ import annotations

import math
import tomllib
from typing import TYPE_CHECKING

import pytest

from llm_prompts.config.migrate.afk_ask_limit import migrate_afk_max_in_flight

if TYPE_CHECKING:
    from pathlib import Path


def _run(config_dir: Path, text: str) -> tuple[dict[str, object], list[str]]:
    (config_dir / "config.toml").write_text(text, "utf-8")
    notes = migrate_afk_max_in_flight()
    return tomllib.loads((config_dir / "config.toml").read_text("utf-8")), notes


def test_the_old_limit_becomes_the_factor_that_gives_it(
    isolated_config_dir: Path,
) -> None:
    config, notes = _run(
        isolated_config_dir, "[work]\nmax_in_flight = 2\nafk_max_in_flight = 6\n"
    )

    assert config == {"work": {"max_in_flight": 2}, "afk": {"limit_factor": 3.0}}
    assert len(notes) == 1
    assert "afk_max_in_flight" in notes[0]


def test_the_default_max_in_flight_is_the_base_when_unset(
    isolated_config_dir: Path,
) -> None:
    config, _ = _run(isolated_config_dir, "[work]\nafk_max_in_flight = 12\n")

    assert config == {"afk": {"limit_factor": 4.0}}


def test_a_limit_the_factor_already_gives_changes_no_factor(
    isolated_config_dir: Path,
) -> None:
    config, _ = _run(
        isolated_config_dir,
        "[afk]\nlimit_factor = 2\n[work]\nmax_in_flight = 3\nafk_max_in_flight = 6\n",
    )

    assert config == {"afk": {"limit_factor": 2}, "work": {"max_in_flight": 3}}


def test_a_set_factor_is_kept_and_the_note_says_the_limit_changed(
    isolated_config_dir: Path,
) -> None:
    config, notes = _run(
        isolated_config_dir,
        "[afk]\nlimit_factor = 2\n[work]\nmax_in_flight = 3\nafk_max_in_flight = 9\n",
    )

    assert config == {"afk": {"limit_factor": 2}, "work": {"max_in_flight": 3}}
    assert "6" in notes[0]


def test_a_project_value_is_removed_with_a_note(isolated_config_dir: Path) -> None:
    config, notes = _run(
        isolated_config_dir,
        '[projects."/p".work]\nafk_max_in_flight = 5\nmax_in_flight = 2\n',
    )

    assert config == {"projects": {"/p": {"work": {"max_in_flight": 2}}}}
    assert "/p" in notes[0]


def test_a_config_without_it_is_left_alone(isolated_config_dir: Path) -> None:
    text = "[work]\nmax_in_flight = 2\n"

    config, notes = _run(isolated_config_dir, text)

    assert config == {"work": {"max_in_flight": 2}}
    assert notes == []


def test_the_old_default_is_dropped_without_a_factor(
    isolated_config_dir: Path,
) -> None:
    config, notes = _run(isolated_config_dir, "[work]\nafk_max_in_flight = 10\n")

    assert config == {}
    assert notes == []


@pytest.mark.parametrize(("base", "old"), [(7, 61), (11, 15), (300, 301)])
def test_the_written_factor_is_short_and_gives_the_old_limit(
    isolated_config_dir: Path, base: int, old: int
) -> None:
    config, _ = _run(
        isolated_config_dir,
        f"[work]\nmax_in_flight = {base}\nafk_max_in_flight = {old}\n",
    )

    factor = config["afk"]["limit_factor"]  # type: ignore[index]
    assert math.floor(base * factor) == old
    assert len(repr(factor)) <= 7
