from __future__ import annotations

import tempfile
from typing import TYPE_CHECKING

import pytest

from support.run.ci import name_check

if TYPE_CHECKING:
    from pathlib import Path


def _stub(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, exit_code: int) -> None:
    monkeypatch.setattr(
        name_check,
        "fetch_blob",
        lambda: (
            "abc123",
            f"import sys\nprint('over allowance')\nsys.exit({exit_code})\n".encode(),
        ),
    )
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path))
    monkeypatch.setattr(name_check, "base_allowlist", lambda _into: [])


@pytest.mark.real_io
def test_a_file_over_its_allowance_fails_the_run(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _stub(monkeypatch, tmp_path, 1)
    assert name_check.main() == 1


@pytest.mark.real_io
def test_a_passing_check_passes_the_run(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _stub(monkeypatch, tmp_path, 0)
    assert name_check.main() == 0


@pytest.mark.real_io
def test_the_script_is_cached_by_its_blob_sha(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _stub(monkeypatch, tmp_path, 0)
    name_check.main()
    assert (tmp_path / "llm-prompts-name-check" / "name_check-abc123.py").exists()


def test_a_failed_fetch_prints_one_line_and_passes(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def fail() -> tuple[str, bytes]:
        raise name_check.FetchError("rate limited")

    monkeypatch.setattr(name_check, "fetch_blob", fail)
    assert name_check.main() == 0
    out = capsys.readouterr().out
    assert out.startswith("name check skipped")
    assert out.count("\n") == 1
