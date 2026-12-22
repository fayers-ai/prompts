"""Render every frontend's installed text at a git ref and diff two renders."""

from __future__ import annotations

import difflib
import functools
import io
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile

from llm_prompts import frontends

_REPO = Path(__file__).resolve().parents[2]
_INSTALL = "from llm_prompts.cli import main; raise SystemExit(main())"

Tree = dict[tuple[str, str], str]

_BOOKKEEPING = frozenset(
    {"installed.json", "installed-update.json", "size-check-passed"}
)


def _checkout(ref: str, into: Path) -> None:
    archive = subprocess.run(
        [shutil.which("git") or "git", "archive", "--format=tar", ref],
        cwd=_REPO,
        capture_output=True,
        check=True,
    ).stdout
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        tar.extractall(into, filter="data")


@functools.cache
def _uv_cache() -> str:
    return subprocess.run(
        [shutil.which("uv") or "uv", "cache", "dir"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


def _install(source: Path, name: str, home: Path) -> None:
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(home / ".config"),
        "XDG_CACHE_HOME": str(home / ".cache"),
        "UV_CACHE_DIR": _uv_cache(),
        "PYTHONPATH": str(source / "src"),
    }
    subprocess.run(
        [
            shutil.which("uv") or "uv",
            "run",
            "--frozen",
            "--project",
            str(source),
            "--python",
            sys.executable,
            "python",
            "-c",
            _INSTALL,
            "install",
            name,
            "--no-update",
            "--root",
            str(home),
        ],
        cwd=source,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )


def render_tree(ref: str | None) -> Tree:
    """Install llm-prompts for every frontend at ``ref`` into a temporary home.

    A ref installs from a checkout of that commit, in the env its lock file pins.
    ``None`` installs from the working tree, uncommitted files included.

    Returns:
        Each installed file's text, keyed by frontend name and path under its home.
    """
    tree: Tree = {}
    with tempfile.TemporaryDirectory(prefix="render-diff-") as tmp:
        source = _REPO
        if ref is not None:
            source = Path(tmp) / "source"
            _checkout(ref, source)
        for name in frontends.names():
            home = Path(tmp) / "homes" / name
            home.mkdir(parents=True)
            _install(source, name, home)
            for path in sorted(home.rglob("*")):
                if path.is_file() and path.name not in _BOOKKEEPING:
                    tree[name, str(path.relative_to(home))] = path.read_text(
                        errors="replace"
                    ).replace(tmp, "<tmp>")
    return tree


def diff_trees(base: Tree, head: Tree) -> dict[tuple[str, str], str]:
    """Compare two rendered trees.

    Returns:
        A unified diff for each (frontend, path) whose text differs.
        A file missing from one tree counts as empty.
    """
    changed: dict[tuple[str, str], str] = {}
    for key in sorted(base.keys() | head.keys()):
        before, after = base.get(key, ""), head.get(key, "")
        if before != after:
            frontend, path = key
            changed[key] = "".join(
                difflib.unified_diff(
                    before.splitlines(keepends=True),
                    after.splitlines(keepends=True),
                    fromfile=f"base/{frontend}/{path}",
                    tofile=f"head/{frontend}/{path}",
                )
            )
    return changed
