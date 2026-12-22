"""Tests for the fai-core 0.11 pin and the managed folders it must not widen."""

from __future__ import annotations

from pathlib import Path
import re
import tomllib
from typing import TYPE_CHECKING
from unittest.mock import patch

from fai_core import FrontendCapability

from llm_prompts.install import get_managed_dirs

if TYPE_CHECKING:
    import pytest

ROOT = Path(__file__).resolve().parents[3]


def _locked_fai_core() -> dict[str, object]:
    lock = tomllib.loads((ROOT / "uv.lock").read_text("utf-8"))
    (package,) = (p for p in lock["package"] if p["name"] == "fai-core")
    return dict(package)


def test_fai_core_floor_is_0_11_0_from_pypi() -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))
    entries = [
        d for d in project["project"]["dependencies"] if re.match(r"fai-core\b", d)
    ]
    assert [e.replace(" ", "") for e in entries] == ["fai-core>=0.11.0"]
    assert "fai-core" not in project.get("tool", {}).get("uv", {}).get("sources", {})

    package = _locked_fai_core()
    assert re.fullmatch(r"0\.11\.\d+", str(package["version"]))
    assert package["source"] == {"registry": "https://pypi.org/simple"}


def test_locked_fai_core_has_tool_call_guards_capability() -> None:
    assert FrontendCapability.TOOL_CALL_GUARDS


def test_managed_dirs_list_skills_not_the_bare_base_folders(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("PI_CODING_AGENT_DIR", raising=False)
    home = tmp_path / "home"
    with patch("llm_prompts.install.Path.home", return_value=home):
        managed = set(get_managed_dirs())

    assert home / ".claude" not in managed
    assert home / ".pi" / "agent" not in managed
    assert home / ".claude" / "skills" in managed
    assert home / ".pi" / "agent" / "skills" in managed
