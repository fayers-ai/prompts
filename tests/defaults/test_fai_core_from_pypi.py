"""Tests that fai-core comes from PyPI, not a git source."""

from __future__ import annotations

from pathlib import Path
import tomllib

_ROOT = Path(__file__).parents[2]


def test_fai_core_is_required_from_the_pypi_registry() -> None:
    pyproject = tomllib.loads((_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    lock = tomllib.loads((_ROOT / "uv.lock").read_text(encoding="utf-8"))
    (core,) = (p for p in lock["package"] if p["name"] == "fai-core")

    assert "fai-core>=0.6.0" in pyproject["project"]["dependencies"]
    assert "fai-core" not in pyproject["tool"]["uv"]["sources"]
    assert core["source"] == {"registry": "https://pypi.org/simple"}
