"""Tests for the duplicate-code check of changed Python and TypeScript files."""

from __future__ import annotations

import subprocess
from typing import TYPE_CHECKING

import pytest

from llm_prompts.guards.dupes.finder import duplicate_findings
from llm_prompts.guards.quality_scope import SINCE_FILE
from llm_prompts.home import state_dir

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.real_io

BODY = "".join(f"    v{i} = x + {i}\n" for i in range(8))
JSCPD_STUB = """#!/bin/sh
for arg in "$@"; do
  case "$arg" in --output=*) out="${arg#--output=}";; esac
done
mkdir -p "$out"
cat > "$out/jscpd-report.json" <<'JSON'
{"duplicates": [{"firstFile": {"name": "a.ts", "start": 1, "end": 9},
 "secondFile": {"name": "b.ts", "start": 3, "end": 11}}]}
JSON
"""


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(repo), *args],  # ruff: ignore[start-process-with-partial-path]
        check=True,
        capture_output=True,
    )


def _repo(path: Path) -> Path:
    path.mkdir()
    _git(path, "init", "-q")
    (path / "pyproject.toml").write_text(
        "[tool.pylint.similarities]\nmin-similarity-lines = 6\n", encoding="utf-8"
    )
    (path / "old.py").write_text(f"def f(x):\n{BODY}    return x\n", encoding="utf-8")
    _git(path, "add", "-A")
    _git(path, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init")
    return path


@pytest.fixture
def quality_on(isolated_config_dir: Path) -> None:
    (isolated_config_dir / "config.toml").write_text(
        "[quality]\nenabled = true\n", encoding="utf-8"
    )
    marker = state_dir(SINCE_FILE)
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text("0", encoding="utf-8")


def test_new_code_copying_existing_code_is_flagged(
    quality_on: None, tmp_path: Path
) -> None:
    repo = _repo(tmp_path / "r")
    (repo / "new.py").write_text(f"def g(x):\n{BODY}    return x\n", encoding="utf-8")

    findings = duplicate_findings(repo)

    assert len(findings) == 1
    assert "new.py" in findings[0]
    assert "old.py" in findings[0]


def test_a_duplicate_outside_the_changed_lines_is_not_flagged(
    quality_on: None, tmp_path: Path
) -> None:
    repo = _repo(tmp_path / "r")
    (repo / "twin.py").write_text(f"def g(x):\n{BODY}    return x\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "twin")
    (repo / "twin.py").write_text(
        f"def g(x):\n{BODY}    return x\n# note\n", encoding="utf-8"
    )

    assert duplicate_findings(repo) == []


def test_python_is_skipped_without_a_pylint_config(
    quality_on: None, tmp_path: Path
) -> None:
    repo = _repo(tmp_path / "r")
    (repo / "pyproject.toml").write_text("", encoding="utf-8")
    (repo / "new.py").write_text(f"def g(x):\n{BODY}    return x\n", encoding="utf-8")

    assert duplicate_findings(repo) == []


def test_python_is_skipped_when_pylint_is_missing(
    quality_on: None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path / "r")
    (repo / "new.py").write_text(f"def g(x):\n{BODY}    return x\n", encoding="utf-8")
    monkeypatch.setattr("shutil.which", lambda _name: None)

    assert duplicate_findings(repo) == []


def test_typescript_duplicates_come_from_the_repo_jscpd(
    quality_on: None, tmp_path: Path
) -> None:
    repo = _repo(tmp_path / "r")
    jscpd = repo / "node_modules" / ".bin" / "jscpd"
    jscpd.parent.mkdir(parents=True)
    jscpd.write_text(JSCPD_STUB, encoding="utf-8")
    jscpd.chmod(0o755)
    (repo / "a.ts").write_text("const a = 1;\n" * 9, encoding="utf-8")
    (repo / "b.ts").write_text("const a = 1;\n" * 11, encoding="utf-8")

    findings = duplicate_findings(repo)

    assert len(findings) == 2
    assert "a.ts:1-9" in findings[1]
    assert "b.ts:3-11" in findings[0]


def test_nothing_runs_when_quality_is_off(
    isolated_config_dir: Path, tmp_path: Path
) -> None:
    repo = _repo(tmp_path / "r")
    (repo / "new.py").write_text(f"def g(x):\n{BODY}    return x\n", encoding="utf-8")

    assert duplicate_findings(repo) == []
