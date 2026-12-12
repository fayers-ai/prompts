"""``work.tracked_projects`` goes, as the work watcher reads ``work.issue_repos``."""

from __future__ import annotations

import tomllib
from typing import TYPE_CHECKING

from llm_prompts.config.migrate_tracked_projects import migrate_tracked_projects

if TYPE_CHECKING:
    from pathlib import Path


def test_tracked_projects_goes_and_the_repo_lists_stay(
    isolated_config_dir: Path,
) -> None:
    (isolated_config_dir / "config.toml").write_text(
        '[work]\nissue_repos = ["acme/app"]\n'
        'own_repos = ["github.com/acme/lib"]\ntracked_projects = ["acme"]\n',
        "utf-8",
    )

    notes = migrate_tracked_projects()

    assert tomllib.loads((isolated_config_dir / "config.toml").read_text("utf-8")) == {
        "work": {
            "issue_repos": ["acme/app", "acme"],
            "own_repos": ["github.com/acme/lib"],
        }
    }
    assert notes == [
        (
            "Removed work.tracked_projects (acme). The work watcher now flags tasks "
            "of a project named in work.issue_repos, or whose repo is. "
            "Added acme to work.issue_repos."
        )
    ]


def test_a_project_already_in_issue_repos_is_not_added_twice(
    isolated_config_dir: Path,
) -> None:
    (isolated_config_dir / "config.toml").write_text(
        '[work]\nissue_repos = ["Acme"]\ntracked_projects = ["acme", "lib"]\n',
        "utf-8",
    )

    notes = migrate_tracked_projects()

    assert tomllib.loads((isolated_config_dir / "config.toml").read_text("utf-8")) == {
        "work": {"issue_repos": ["Acme", "lib"]}
    }
    assert notes[0].endswith("Added lib to work.issue_repos.")


def test_a_config_without_tracked_projects_is_left_alone(
    isolated_config_dir: Path,
) -> None:
    text = '[work]\nissue_repos = ["acme/app"]\n'
    (isolated_config_dir / "config.toml").write_text(text, "utf-8")

    assert migrate_tracked_projects() == []
    assert (isolated_config_dir / "config.toml").read_text("utf-8") == text
