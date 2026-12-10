"""Tests for the tidy-code skill's net-reduction gate script."""

from __future__ import annotations

from types import ModuleType

import pytest
from conftest import FakeSubprocess, load_skill_script, run_script_main


@pytest.fixture
def mod() -> ModuleType:
    """Load the check_reduction script as a module."""
    return load_skill_script("tidy-code", "check_reduction.py")


class TestParseNumstat:
    """Tests for summing added/removed counts from numstat output."""

    def test_sums_across_files(self, mod: ModuleType) -> None:
        added, removed = mod.parse_numstat("3\t7\ta.py\n1\t2\tb.py\n")
        assert (added, removed) == (4, 9)

    def test_skips_binary_files(self, mod: ModuleType) -> None:
        added, removed = mod.parse_numstat("-\t-\timg.png\n5\t1\ta.py\n")
        assert (added, removed) == (5, 1)

    def test_empty_output_is_zero(self, mod: ModuleType) -> None:
        assert mod.parse_numstat("") == (0, 0)


class TestEvaluate:
    """Tests for the threshold-band classification."""

    def test_net_negative_passes(self, mod: ModuleType) -> None:
        result = mod.evaluate(added=2, removed=10)
        assert result["net"] == -8
        assert result["pass"] is True

    def test_neutral_band_passes(self, mod: ModuleType) -> None:
        result = mod.evaluate(added=8, removed=5)
        assert result["net"] == 3
        assert result["pass"] is True

    def test_boundary_plus_five_passes(self, mod: ModuleType) -> None:
        result = mod.evaluate(added=5, removed=0)
        assert result["pass"] is True

    def test_beyond_band_fails(self, mod: ModuleType) -> None:
        result = mod.evaluate(added=6, removed=0)
        assert result["net"] == 6
        assert result["pass"] is False


class TestMain:
    """Tests for the CLI entrypoint's wiring into git diff."""

    def test_net_negative_diff_exits_zero(
        self,
        mod: ModuleType,
        fake_subprocess: FakeSubprocess,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        fake_subprocess.on("diff", "--numstat", stdout="1\t5\tf.txt\n")

        code, result = run_script_main(mod, capsys)

        assert result["pass"] is True
        assert code == 0

    def test_net_positive_diff_exits_one(
        self,
        mod: ModuleType,
        fake_subprocess: FakeSubprocess,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        fake_subprocess.on("diff", "--numstat", stdout="20\t1\tf.txt\n")

        code, result = run_script_main(mod, capsys)

        assert result["pass"] is False
        assert code == 1
