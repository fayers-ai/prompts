"""A sharded testmon run reruns only the tests that depend on a changed file."""

from __future__ import annotations

from pathlib import Path
import re
import shutil
import subprocess
import sys

import pytest

SHARD_HOOK = Path(__file__).parents[1] / "support" / "run" / "shard.py"
SHARD = "1/2"
PER_FILE = 6


def _write(root: Path, source: str) -> None:
    (root / "pkg").mkdir(exist_ok=True)
    (root / "pkg" / "__init__.py").write_text("")
    (root / "pkg" / f"{source}.py").write_text(f"def {source}(x):\n    return x + 1\n")
    body = "".join(
        f"def test_{source}_{n}():\n    assert {source}(1) == 2\n"
        for n in range(PER_FILE)
    )
    (root / f"test_{source}.py").write_text(
        f"from pkg.{source} import {source}\n{body}"
    )


def _project(root: Path) -> None:
    shutil.copy(SHARD_HOOK, root / "shardhook.py")
    (root / "conftest.py").write_text(
        "from shardhook import pytest_collection_modifyitems\n"
    )
    for source in ("alpha", "beta"):
        _write(root, source)


def _run(root: Path, *args: str) -> set[str]:
    """Run one shard and return the node ids that passed."""
    result = subprocess.run(
        [
            sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "-n", "2",
            "--dist", "worksteal", "-rA", "--no-header", *args,
        ],
        cwd=root,
        env={"PATH": "/usr/bin:/bin", "TEST_SHARD": SHARD},
        capture_output=True,
        text=True,
        check=False,
    )  # fmt: skip
    assert result.returncode in {0, 5}, result.stdout + result.stderr
    return set(re.findall(r"^PASSED (\S+)", result.stdout, re.MULTILINE))


@pytest.mark.real_io
@pytest.mark.parametrize("coverage", [[], ["--cov=."]], ids=["plain", "cov"])
def test_a_shard_reruns_only_the_tests_that_depend_on_a_changed_file(
    tmp_path: Path, coverage: list[str]
) -> None:
    _project(tmp_path)
    baseline = _run(tmp_path, "--testmon", "--testmon-noselect", *coverage)
    assert {n.split("::")[0] for n in baseline} == {"test_alpha.py", "test_beta.py"}
    assert _run(tmp_path, "--testmon", *coverage) == set()

    (tmp_path / "pkg" / "alpha.py").write_text("def alpha(x):\n    return x + 1 + 0\n")
    rerun = _run(tmp_path, "--testmon", *coverage)
    assert rerun
    assert {n.split("::")[0] for n in rerun} == {"test_alpha.py"}
    assert _run(tmp_path, "--testmon", *coverage) == set()
