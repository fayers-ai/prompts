"""The pylint config avoids parallel jobs, which need dill and break on Python 3.15."""

from pathlib import Path
import tomllib

PYPROJECT = Path(__file__).parent.parent / "pyproject.toml"


def test_pylint_runs_single_process() -> None:
    config = tomllib.loads(PYPROJECT.read_text())
    assert config["tool"]["pylint"]["main"]["jobs"] == 1
