"""Tests for the pi-context forks.json content."""

import json
from pathlib import Path

import pytest

from llm_prompts.guards.quality_limits import TEST_PATH
from llm_prompts.pi.fork_limits import fork_limits_json


@pytest.mark.parametrize(
    ("config", "expected"),
    [
        ("", {"maxReaders": 10, "maxWork": 3, "maxWorkAfk": 10, "maxFileLines": 400}),
        (
            "[maintenance]\nenabled = true\n",
            {
                "maxReaders": 10,
                "maxWork": 3,
                "maxWorkAfk": 10,
                "maxFileLines": 400,
                "maintenance": True,
            },
        ),
        (
            '[maintenance]\ndir = "~/maint"\n',
            {
                "maxReaders": 10,
                "maxWork": 3,
                "maxWorkAfk": 10,
                "maxFileLines": 400,
                "maintenanceDir": "~",
            },
        ),
        (
            "[forks]\nmax_live = 2\nmax_readers = 4\n[work]\nafk_max_in_flight = 6\n",
            {
                "maxLive": 2,
                "maxReaders": 4,
                "maxWork": 3,
                "maxWorkAfk": 6,
                "maxFileLines": 400,
            },
        ),
    ],
)
def test_fork_limits_hold_only_the_values_that_are_set(
    isolated_config_dir: Path, config: str, expected: dict[str, object]
) -> None:
    (isolated_config_dir / "config.toml").write_text(config, encoding="utf-8")

    if "maintenanceDir" in expected:
        expected["maintenanceDir"] = str(Path.home() / "maint")
    assert json.loads(fork_limits_json()) == expected | {
        "afkFactor": 1.0,
        "testPath": TEST_PATH.pattern,
        "maxGrownFileLines": 440,
    }


def test_fork_limits_hold_each_project_keys_pi_limits(
    isolated_config_dir: Path,
) -> None:
    (isolated_config_dir / "config.toml").write_text(
        '[projects."~/git/a".work]\nmax_in_flight = 5\n'
        '[projects."~/git/a".quality]\nmax_file_lines = 100\nenabled = true\n'
        '[projects."~/git/b".reviews]\nmax_in_flight = 1\n',
        encoding="utf-8",
    )

    assert json.loads(fork_limits_json())["projects"] == {
        str((Path.home() / "git" / "a").resolve()): {
            "maxWork": 5,
            "maxFileLines": 100,
            "maxGrownFileLines": 110,
        }
    }
