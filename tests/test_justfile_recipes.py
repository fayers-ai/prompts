"""Tests for the justfile check recipes."""

from __future__ import annotations

import os
import pty
import shutil
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.real_io

JUSTFILE = Path(__file__).parent.parent / "justfile"


@pytest.mark.parametrize(
    ("git_exit", "passes"),
    [(0, False), (1, True), (128, False)],
    ids=["match", "no-match", "git-error"],
)
def test_ascii_code_passes_only_when_git_grep_finds_nothing(
    tmp_path: Path, git_exit: int, *, passes: bool
) -> None:
    just = shutil.which("just")
    if not just:
        pytest.skip("just is not on PATH")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake_git = bin_dir / "git"
    fake_git.write_text(f"#!/bin/sh\nexit {git_exit}\n", encoding="utf-8")
    fake_git.chmod(0o755)

    ran = subprocess.run(
        [
            just,
            "--justfile",
            str(JUSTFILE),
            "--working-directory",
            str(tmp_path),
            "ascii-code",
        ],
        env={"PATH": f"{bin_dir}:/usr/bin:/bin"},
        capture_output=True,
        text=True,
        check=False,
    )

    assert (ran.returncode == 0) is passes


def test_ascii_code_starts_no_pager_on_a_terminal(tmp_path: Path) -> None:
    just = shutil.which("just")
    if not just:
        pytest.skip("just is not on PATH")
    git = shutil.which("git")
    assert git
    subprocess.run([git, "init", "-q", str(tmp_path)], check=True)
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    subprocess.run([git, "-C", str(tmp_path), "add", "a.py"], check=True)
    paged = tmp_path / "paged"
    leader, follower = pty.openpty()
    try:
        ran = subprocess.run(
            [
                just,
                "--justfile",
                str(JUSTFILE),
                "--working-directory",
                str(tmp_path),
                "ascii-code",
            ],
            env={
                "PATH": f"{Path(git).parent}:/usr/bin:/bin",
                "HOME": str(tmp_path),
                "GIT_PAGER": f"touch {paged}",
            },
            stdout=follower,
            stderr=follower,
            check=False,
        )
    finally:
        os.close(follower)
        os.close(leader)

    assert ran.returncode == 0
    assert not paged.exists()


@pytest.mark.parametrize("linked", [True, False], ids=["symlink", "own-dir"])
def test_pnpm_refuses_to_install_through_a_linked_node_modules(
    tmp_path: Path, *, linked: bool
) -> None:
    just = shutil.which("just")
    if not just:
        pytest.skip("just is not on PATH")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    installed = tmp_path / "installed"
    fake_pnpm = bin_dir / "pnpm"
    fake_pnpm.write_text(f"#!/bin/sh\ntouch {installed}\n", encoding="utf-8")
    fake_pnpm.chmod(0o755)
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    if linked:
        other = tmp_path / "other"
        other.mkdir()
        (checkout / "node_modules").symlink_to(other)

    ran = subprocess.run(
        [
            just,
            "--justfile",
            str(JUSTFILE),
            "--working-directory",
            str(checkout),
            "_pnpm",
        ],
        env={"PATH": f"{bin_dir}:/usr/bin:/bin"},
        capture_output=True,
        text=True,
        check=False,
    )

    assert (ran.returncode == 0) is not linked
    assert installed.exists() is not linked
    assert ("node_modules is a symlink" in ran.stderr) is linked


def test_validate_mods_copies_each_plugin_whole_where_cp_drops_a_trailing_slash_dir(
    tmp_path: Path,
) -> None:
    just = shutil.which("just")
    if not just:
        pytest.skip("just is not on PATH")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    bsd_cp = bin_dir / "cp"
    bsd_cp.write_text(
        '#!/bin/sh\nsrc="$2"\ncase "$src" in */) src="$src." ;; esac\n'
        'exec /bin/cp -r "$src" "$3"\n',
        encoding="utf-8",
    )
    bsd_cp.chmod(0o755)
    fake_claude = bin_dir / "claude"
    fake_claude.write_text('#!/bin/sh\ntest -d "$4/core"\n', encoding="utf-8")
    fake_claude.chmod(0o755)

    ran = subprocess.run(
        [just, "--justfile", str(JUSTFILE), "validate-mods"],
        env={"PATH": f"{bin_dir}:/usr/bin:/bin"},
        capture_output=True,
        text=True,
        check=False,
    )

    assert ran.returncode == 0, ran.stderr


def test_ts_lint_runs_biome_without_a_reinstall_and_names_its_log_on_failure(
    tmp_path: Path,
) -> None:
    just = shutil.which("just")
    if not just:
        pytest.skip("just is not on PATH")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    calls = tmp_path / "calls"
    fake_pnpm = bin_dir / "pnpm"
    fake_pnpm.write_text(
        "#!/bin/sh\n"
        f'echo "$RAYON_NUM_THREADS $*" >> {calls}\n'
        'case "$*" in *exec*) echo panicked >&2; exit 101;; esac\n',
        encoding="utf-8",
    )
    fake_pnpm.chmod(0o755)

    ran = subprocess.run(
        [
            just,
            "--justfile",
            str(JUSTFILE),
            "--working-directory",
            str(tmp_path),
            "ts-lint",
        ],
        env={"PATH": f"{bin_dir}:/usr/bin:/bin", "TMPDIR": str(tmp_path)},
        capture_output=True,
        text=True,
        check=False,
    )

    exec_call = calls.read_text(encoding="utf-8").splitlines()[-1]
    assert ran.returncode == 101
    assert exec_call.startswith(
        "4 --config.verify-deps-before-run=false exec biome lint"
    )
    assert "--log-file=" + str(tmp_path) in exec_call
    assert "panicked" in ran.stdout
    assert f"Its log is {tmp_path}/biome-lint-" in ran.stderr


@pytest.mark.parametrize(
    "variable", ["EDITOR", "VISUAL", "GIT_EDITOR", "GIT_SEQUENCE_EDITOR"]
)
def test_recipes_run_with_a_non_interactive_editor(
    tmp_path: Path, variable: str
) -> None:
    just = shutil.which("just")
    if not just:
        pytest.skip("just is not on PATH")
    (tmp_path / "justfile").write_text(
        f'import "{JUSTFILE}"\n\nshow:\n    @printf "%s" "${variable}"\n',
        encoding="utf-8",
    )

    ran = subprocess.run(
        [just, "show"],
        cwd=tmp_path,
        env={**os.environ, variable: "vi"},
        capture_output=True,
        text=True,
        check=False,
    )

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == "true"


def _recipe(name: str) -> str:
    return subprocess.run(
        [shutil.which("just") or "just", "--show", name],
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def test_baseline_recipe_builds_a_fresh_testmon_database_with_coverage() -> None:
    body = _recipe("test-baseline")
    for flag in ("--testmon --testmon-noselect", "--cov=.", "TEST_SHARD={{ shard }}"):
        assert flag in body
    assert "--nf" not in body
    assert " -k " not in body


def test_cov_affected_recipe_falls_back_to_the_full_shard_on_all() -> None:
    body = _recipe("test-cov-affected")
    assert '"$mapped" = ALL' in body
    assert "test-cov {{ shard }}" in body
    assert "-p no:testmon" in body
