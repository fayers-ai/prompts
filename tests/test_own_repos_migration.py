"""``work.issue_repos`` and ``work.tracked_projects`` fold into ``work.own_repos``."""

from __future__ import annotations

import tomllib
from typing import TYPE_CHECKING

from llm_prompts.config.migrate_own_repos import migrate_own_repos

if TYPE_CHECKING:
    from pathlib import Path


def _read(config_dir: Path) -> dict[str, dict[str, list[str]]]:
    return tomllib.loads((config_dir / "config.toml").read_text("utf-8"))


def test_unmatched_entries_are_listed_and_never_added(
    isolated_config_dir: Path,
) -> None:
    (isolated_config_dir / "config.toml").write_text(
        '[work]\nissue_repos = ["acme/app"]\n'
        'own_repos = ["github.com/acme/lib"]\ntracked_projects = ["acme"]\n',
        "utf-8",
    )

    notes = migrate_own_repos()

    assert _read(isolated_config_dir) == {
        "work": {"own_repos": ["github.com/acme/lib"]}
    }
    assert len(notes) == 1
    assert "Removed work.issue_repos and work.tracked_projects." in notes[0]
    assert "not in work.own_repos: acme/app, acme. Add" in notes[0]


def test_entries_an_own_pattern_matches_are_dropped_without_a_note(
    isolated_config_dir: Path,
) -> None:
    (isolated_config_dir / "config.toml").write_text(
        '[work]\nissue_repos = ["acme/app"]\nown_repos = ["github.com/acme/*"]\n',
        "utf-8",
    )

    assert migrate_own_repos() == []
    assert _read(isolated_config_dir) == {"work": {"own_repos": ["github.com/acme/*"]}}


def test_a_config_without_the_old_settings_is_left_alone(
    isolated_config_dir: Path,
) -> None:
    text = '[work]\nown_repos = ["github.com/acme/*"]\n'
    (isolated_config_dir / "config.toml").write_text(text, "utf-8")

    assert migrate_own_repos() == []
    assert (isolated_config_dir / "config.toml").read_text("utf-8") == text
