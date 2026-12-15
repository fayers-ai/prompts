from __future__ import annotations

from typing import TYPE_CHECKING

from affected import ALL, select, touches

if TYPE_CHECKING:
    from pathlib import Path


def _write(root: Path, name: str, text: str = "") -> None:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def test_a_prompt_change_selects_the_tests_that_name_it_or_check_prompts(
    tmp_path: Path,
) -> None:
    _write(tmp_path, "tests/test_reads.py", "real_prompts 'git-rule'\n")
    _write(tmp_path, "tests/test_any_prompt.py", "real_prompts\n")
    _write(tmp_path, "tests/test_prose.py", "the git-rule text\n")
    _write(tmp_path, "tests/test_prompt_sizes.py")
    _write(tmp_path, "tests/test_other.py", "def test_x(): ...\n")
    changed = ["src/llm_prompts/prompts/shared/rules/git-rule.md"]
    assert select(tmp_path, "python", changed) == [
        "tests/test_prompt_sizes.py",
        "tests/test_reads.py",
    ]


def test_a_data_file_selects_the_tests_that_name_it(tmp_path: Path) -> None:
    _write(tmp_path, "tests/test_bench.py", "scenarios dir\n")
    _write(tmp_path, "tests/test_other.py", "")
    changed = ["src/llm_prompts/benchmark/scenarios/x.toml"]
    assert select(tmp_path, "python", changed) == ["tests/test_bench.py"]


def test_a_ts_change_selects_tests_that_import_it_directly_or_indirectly(
    tmp_path: Path,
) -> None:
    _write(tmp_path, "tests/ts/a.test.ts", "import { f } from './helpers.ts'\n")
    _write(tmp_path, "tests/ts/helpers.ts", "export * from '../../src/dep.js'\n")
    _write(tmp_path, "src/dep.js")
    _write(tmp_path, "tests/ts/b.test.ts", "import x from 'node:fs'\n")
    assert select(tmp_path, "ts", ["src/dep.js"]) == ["tests/ts/a.test.ts"]


def test_a_shared_test_helper_or_config_change_runs_everything(
    tmp_path: Path,
) -> None:
    for name in (
        "tests/conftest.py",
        "pyproject.toml",
        "justfile",
        "tests/ts/clean-env.ts",
    ):
        assert select(tmp_path, "python", [name]) == [ALL]


def test_static_checks_run_only_for_the_kinds_of_file_that_changed() -> None:
    assert touches(["src/a.py"], "py")
    assert not touches(["src/a.py"], "ts")
    assert touches(["x/a.ts"], "ts")
    assert not touches(["x/a.md"], "py")
    assert touches(["pyproject.toml"], "ts")
