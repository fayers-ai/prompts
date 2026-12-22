"""Tests for the tautological-test check."""

from __future__ import annotations

import ast
import subprocess
from typing import TYPE_CHECKING

import pytest

from llm_prompts.guards.quality_scope import SINCE_FILE
from llm_prompts.guards.quality_tautology import tautology_findings
from llm_prompts.home import state_dir

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.real_io

SOURCE = """ENDPOINT = "https://example.test/api"
KINDS = ("a", "b")
SECTIONS = {"Main": ("x",), "Other": ("y",)}


class Thing:
    retries = 3


def double(value):
    return value * 2
"""


@pytest.fixture(autouse=True)
def quality_on_since_epoch(isolated_config_dir: Path) -> None:
    """Turn quality checks on, and count every test repo as made after that."""
    (isolated_config_dir / "config.toml").write_text(
        "[quality]\nenabled = true\n", encoding="utf-8"
    )
    marker = state_dir(SINCE_FILE)
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text("0", encoding="utf-8")


def _findings(tmp_path: Path, test: str, *, extra: str = "") -> list[str]:
    repo = tmp_path / "repo"
    (repo / "tests").mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
    (repo / "mod.py").write_text(SOURCE, encoding="utf-8")
    (repo / "unrelated.py").write_text(extra, encoding="utf-8")
    (repo / "tests" / "test_mod.py").write_text(test, encoding="utf-8")
    return tautology_findings(repo)


def test_flags_a_test_that_only_repeats_a_source_literal(tmp_path: Path) -> None:
    findings = _findings(
        tmp_path,
        "import mod\n\n\ndef test_fixed():\n"
        '    assert mod.ENDPOINT == "https://example.test/api"\n'
        '    assert mod.KINDS == ("a", "b")\n'
        '    assert mod.SECTIONS["Main"] == ("x",)\n'
        '    assert "x" not in mod.SECTIONS["Other"]\n'
        "    assert mod.Thing.retries == 3\n",
    )
    assert len(findings) == 1
    assert "tests/test_mod.py" in findings[0]
    assert "test_fixed" in findings[0]


def test_parses_only_source_files_that_hold_an_asserted_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    unrelated = "OTHER = 1\nprint(mod.ENDPOINT)\nENDPOINT = build()\n"
    parsed: list[str] = []
    parse = ast.parse

    def record(source: str) -> ast.Module:
        parsed.append(source)
        return parse(source)

    monkeypatch.setattr(ast, "parse", record)
    findings = _findings(
        tmp_path,
        'def test_fixed():\n    assert mod.ENDPOINT == "https://example.test/api"\n',
        extra=unrelated,
    )
    assert findings
    assert unrelated not in parsed


@pytest.mark.parametrize(
    "source",
    [
        "FOUND: int = 7\n",
        "FOUND = OTHER = 7\n",
        "OTHER = FOUND = 7\n",
        "FOUND = \\\n    7\n",
        "FOUND: Final[\n    int\n] = 7\n",
        "if True: FOUND = +7\n",
        "class A:\n\tFOUND=7\n",
    ],
)
def test_finds_the_literal_in_each_assignment_form(tmp_path: Path, source: str) -> None:
    test = "def test_fixed():\n    assert mod.FOUND == 7\n"

    assert _findings(tmp_path, test, extra=source)


@pytest.mark.parametrize(
    "body",
    [
        "    assert mod.double(2) == 4\n",
        "    assert mod.ENDPOINT == 'https://example.test/api'\n    assert mod.double(1) == 2\n",
        "    assert mod.ENDPOINT == 'https://other.test'\n",
        "    result = mod.double(3)\n    assert result == 6\n",
        "    assert mod.ENDPOINT.startswith('https')\n",
        "    with pytest.raises(TypeError):\n        mod.double(None)\n",
        "    assert mod.KINDS == tuple(sorted(mod.KINDS))\n",
        "    assert unknown.value == 3\n",
        "    mod.double(1)\n",
        "    assert mod.make().ENDPOINT == 'https://example.test/api'\n",
        "    assert mod.make()['Main'] == ('x',)\n",
    ],
)
def test_ignores_tests_of_behaviour(tmp_path: Path, body: str) -> None:
    assert _findings(tmp_path, f"import mod\n\n\ndef test_it():\n{body}") == []


def test_finds_the_literal_in_a_tracked_file_that_is_ignored(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    (repo / "build").mkdir(parents=True)
    subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
    (repo / "build" / "mod.py").write_text("FOUND = 7\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "build/mod.py"], check=True)
    (repo / ".gitignore").write_text("build\n", encoding="utf-8")
    test = "def test_fixed():\n    assert mod.FOUND == 7\n"
    (repo / "test_mod.py").write_text(test, encoding="utf-8")

    assert tautology_findings(repo)


def test_finds_the_literal_when_git_always_colours_output(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "color.ui", "always"], check=True)

    assert _findings(
        tmp_path,
        "import mod\n\n\ndef test_fixed():\n    assert mod.Thing.retries == 3\n",
    )
