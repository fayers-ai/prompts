"""Tests for the pi extension default-factory check."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from fai_core.definitions.ai.frontends.pi import Pi
import pytest

from llm_prompts.commands.sources import _run_extension_factory_check
from llm_prompts.frontends import source_dir
from llm_prompts.pi.extension_factories import (
    find_missing_default_factory,
    find_missing_header_items,
    find_missing_summary_header,
)

CORE_ROOT = Path(__file__).parents[1] / "src" / "llm_prompts" / "prompts"


def _write_extension(root: Path, name: str, source: str) -> Path:
    path = source_dir(root, Pi) / "extensions" / f"{name}.ts"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(source, encoding="utf-8")
    return path


def test_lists_only_extensions_without_a_default_factory(tmp_path: Path) -> None:
    _write_extension(tmp_path, "sync", "export default function (pi) {}\n")
    _write_extension(tmp_path, "async", "export default async function (pi) {}\n")
    missing = _write_extension(tmp_path, "named", "export function factory(pi) {}\n")

    assert find_missing_default_factory([tmp_path]) == [missing]


def test_root_without_extensions_dir_is_ignored(tmp_path: Path) -> None:
    assert find_missing_default_factory([tmp_path]) == []


def test_lists_only_extensions_not_starting_with_a_summary(tmp_path: Path) -> None:
    _write_extension(tmp_path, "good", "// Does a thing.\n// Env: X (y)\n")
    no_comment = _write_extension(tmp_path, "bare", "import x from 'x';\n")
    env_first = _write_extension(tmp_path, "env", "// Env: X (y)\n")
    empty = _write_extension(tmp_path, "empty", "// \n// Does a thing.\n")

    assert find_missing_summary_header([tmp_path]) == [no_comment, empty, env_first]


def test_directory_extension_is_checked_by_its_index_file_only(tmp_path: Path) -> None:
    directory = source_dir(tmp_path, Pi) / "extensions" / "suite"
    directory.mkdir(parents=True)
    index = directory / "index.ts"
    index.write_text("import x from './helper.ts';\n", encoding="utf-8")
    (directory / "helper.ts").write_text("export const x = 1;\n", encoding="utf-8")

    assert find_missing_default_factory([tmp_path]) == [index]
    assert find_missing_summary_header([tmp_path]) == [index]


def test_shipped_extensions_name_every_registered_tool_and_command() -> None:
    assert find_missing_header_items([CORE_ROOT]) == []


def test_dev_check_names_the_file_and_tool_missing_from_a_header(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    extension = _write_extension(
        tmp_path,
        "demo",
        "// Does a thing.\nexport default function (pi) {\n"
        '  pi.registerTool({ name: "demo" });\n}\n',
    )

    with (
        patch("llm_prompts.cli._size_guard_roots", return_value=[tmp_path]),
        pytest.raises(SystemExit) as raised,
    ):
        _run_extension_factory_check()

    output = capsys.readouterr().out
    assert raised.value.code != 0
    assert any(
        str(extension) in line and "demo" in line for line in output.splitlines()
    )


def test_folder_registration_is_reported_against_the_index_header(
    tmp_path: Path,
) -> None:
    _write_extension(
        tmp_path, "suite/index", "// Suite.\nexport default function (pi) {}\n"
    )
    _write_extension(
        tmp_path,
        "suite/feature",
        'export function register(pi) {\n  pi.registerCommand("demo", {});\n}\n',
    )

    missing = find_missing_header_items([tmp_path])

    assert any("suite/index.ts" in line and "/demo" in line for line in missing)


def test_file_imported_only_by_another_entry_counts_for_that_entry(
    tmp_path: Path,
) -> None:
    _write_extension(
        tmp_path, "suite/index", "// Suite.\nexport default function (pi) {}\n"
    )
    _write_extension(
        tmp_path,
        "suite/feature",
        'export function register(pi) {\n  pi.registerCommand("demo", {});\n}\n',
    )
    _write_extension(
        tmp_path,
        "host",
        "// Host.\n// Commands: /demo\n"
        'import { register } from "./suite/feature.ts";\n'
        "export default function (pi) {\n  register(pi);\n}\n",
    )

    assert find_missing_header_items([tmp_path]) == []


def test_file_imported_inside_its_folder_stays_with_the_folder(
    tmp_path: Path,
) -> None:
    _write_extension(
        tmp_path,
        "suite/index",
        "// Suite.\n"
        'import { register } from "./feature.ts";\n'
        "export default function (pi) {\n  register(pi);\n}\n",
    )
    _write_extension(
        tmp_path,
        "suite/feature",
        'export function register(pi) {\n  pi.registerCommand("demo", {});\n}\n',
    )
    _write_extension(
        tmp_path,
        "host",
        "// Host.\n"
        'import { register } from "./suite/feature.ts";\n'
        "export default function (pi) {\n  register(pi);\n}\n",
    )

    missing = find_missing_header_items([tmp_path])

    assert any("suite/index.ts" in line and "/demo" in line for line in missing)
    assert not any("host.ts" in line for line in missing)


@pytest.mark.parametrize(
    "first_line", ["// Tools: demo", "// Features: demo", "// Keys: ctrl+x"]
)
def test_summary_check_lists_an_extension_starting_with_a_structured_line(
    tmp_path: Path, first_line: str
) -> None:
    extension = _write_extension(tmp_path, "demo", first_line + "\n")

    assert find_missing_summary_header([tmp_path]) == [extension]
