from __future__ import annotations

import json
import os
import re
import subprocess
from typing import TYPE_CHECKING

import pytest
import run_slot

if TYPE_CHECKING:
    from pathlib import Path

_HEAVY = re.compile(
    r"uv run (mypy|pytest)|pnpm type-check|node --test --test-concurrency|\{\{just_executable\}\} _full"
)
_UNDER_SLOT = re.compile(r"(\w+=\S*\s+)*\{\{slot\}\} .*")


def test_a_taken_slot_frees_up_when_its_holder_closes(tmp_path: Path) -> None:
    first = run_slot.try_slot(tmp_path, 1)
    assert first is not None
    assert run_slot.try_slot(tmp_path, 1) is None
    os.close(first)
    assert run_slot.try_slot(tmp_path, 1) is not None


@pytest.mark.real_io
def test_heavy_recipes_run_their_heavy_command_under_the_slot() -> None:
    recipes = json.loads(
        subprocess.check_output(["just", "--dump", "--dump-format", "json"])
    )["recipes"]
    checked = 0
    for name, recipe in recipes.items():
        for line in recipe["body"]:
            text = "".join(
                p if isinstance(p, str) else "{{" + p[0][1] + "}}" for p in line
            )
            if match := _HEAVY.search(text):
                assert _UNDER_SLOT.fullmatch(text[: match.start()]), (name, text)
                checked += 1
    assert checked == 6
