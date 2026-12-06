"""The home directory every installed path is derived from."""

from __future__ import annotations

import os
import pwd
import shlex
import sqlite3
from contextlib import closing
from pathlib import Path

from . import tool_paths

TOOL = "llm-prompts"
TOOLS = ("cline-hooks", "llm-prompts", "mcp-memory")
_KIND_OF_FILE_IN_OLD_CONFIG = {
    "contribute-worktrees.json": "data",
    "receipts.json": "data",
    "primary-blocks.json": "state",
    "telemetry.json": "state",
}
_SQLITE_HEADER = b"SQLite format 3\x00"
_STATE_FILES_IN_OLD_DATA = (
    "auto-update.lock",
    "auto-update-failed.json",
    "auto-update.log",
    ".llm-prompts-pyproject-stamp",
    ".llm-prompts-checkout-stamp",
)


def _kind_in_old_config(name: str) -> str:
    bare = name.lstrip(".")
    return next(
        (
            kind
            for file, kind in _KIND_OF_FILE_IN_OLD_CONFIG.items()
            if bare == file or bare.startswith(f"{file}.")
        ),
        "config",
    )


def _old_dirs(tools: tuple[str, ...] = TOOLS) -> list[Path]:
    if os.environ.get(tool_paths.ROOT_ENV):
        return []
    return [
        old
        for tool in tools
        for kind in tool_paths.KINDS
        if (old := tool_paths.old_tool_dir(tool, kind))
        != tool_paths.tool_dir(tool, kind)
        and old.is_dir()
        and any(old.iterdir())
    ]


def _is_database(path: Path) -> bool:
    """Return whether a file is a SQLite database, or cannot be read to tell."""
    try:
        with path.open("rb") as file:
            return file.read(len(_SQLITE_HEADER)) == _SQLITE_HEADER
    except OSError:
        return True


def _is_memory_database(path: Path) -> bool:
    try:
        with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)) as db:
            return bool(
                db.execute(
                    "select 1 from sqlite_master where type = 'table' and name = 'entities'"
                ).fetchone()
            )
    except sqlite3.Error:
        return False


def _databases(folder: Path) -> list[Path]:
    """Return the SQLite databases under a folder, found by their file header."""
    return sorted(
        path for path in folder.rglob("*") if path.is_file() and _is_database(path)
    )


def old_memory_databases() -> list[Path]:
    """Return the memory databases left in a folder mcp-memory used before its current folders."""
    return [
        path
        for old in _old_dirs(("mcp-memory",))
        for path in _databases(old)
        if _is_memory_database(path)
    ]


def leftovers() -> list[Path]:
    """Return the user's files and folders left at a place a tool used before its current folders.

    Nothing reads or removes them. A folder holding a memory database file is never listed.
    """
    from .benchmark.cell.audit import live_memory

    if os.environ.get(tool_paths.ROOT_ENV):
        return []
    database = live_memory()[0]
    found = [
        old
        for old in _old_dirs()
        if not database.is_relative_to(old)
        and not any(old.rglob("memory.db*"))
        and not _databases(old)
    ]
    folders = {kind: tool_paths.tool_dir(TOOL, kind) for kind in tool_paths.KINDS}
    if folders["data"] != folders["state"]:
        found += [
            folders["data"] / name
            for name in _STATE_FILES_IN_OLD_DATA
            if (folders["data"] / name).exists()
        ]
    if folders["config"].is_dir():
        found += sorted(
            path
            for path in folders["config"].iterdir()
            if folders[_kind_in_old_config(path.name)] != folders["config"]
        )
    return found


def leftovers_report() -> str:
    """Return doctor's report of the memory databases to move and the files to delete."""
    databases, found = old_memory_databases(), leftovers()
    lines = []
    if databases:
        lines += [
            "Memory databases at an old path. Do not delete them. Stop mcp-memory's server,",
            "then move it to mcp-memory's current path:"
            if len(databases) == 1
            else "then move the one to keep to mcp-memory's current path and keep the others:",
            *(
                f"  mcp-memory utils migrate-db --source {shlex.quote(tilde(db))}"
                for db in databases
            ),
        ]
    if found:
        lines += [
            "Files left at old paths. Nothing reads them, so you can delete them:",
            *(f"  {tilde(path)}" for path in found),
        ]
    return "\n".join(lines) or "No leftover files at old paths."


class Home:
    """The install root, or the user's home directory when none is set."""

    def __init__(self) -> None:
        """Start without an install root."""
        self.root: Path | None = None

    def user_home(self) -> Path:
        """Return the install root, defaulting to the user's home directory."""
        return self.root or Path.home()

    def is_rooted(self) -> bool:
        """Return whether an install root replaces the user's home directory."""
        return self.root is not None

    def tool_dir(self, kind: str, name: str = "") -> Path:
        """Return ``name`` in the llm-prompts ``kind`` folder, under the install root when one is set."""
        return tool_paths.tool_dir(TOOL, kind, home=self.root) / name

    def live_dir(self, kind: str, name: str = "") -> Path:
        """Return ``name`` in the user's llm-prompts ``kind`` folder, ignoring any install root."""
        return tool_paths.tool_dir(TOOL, kind) / name

    def config_dir(self) -> Path:
        """Return the llm-prompts config directory under the install root."""
        return self.tool_dir("config")


_HOME = Home()


def user_home() -> Path:
    """Return the install root, defaulting to the user's home directory."""
    return _HOME.user_home()


def account_home() -> Path | None:
    """Return the account's home directory from the password database, ignoring ``$HOME``.

    Returns:
        The account's home directory, or None where the account has no entry.
    """
    try:
        return Path(pwd.getpwuid(os.getuid()).pw_dir)
    except KeyError:
        return None


def clones_dir() -> Path:
    """Return the directory holding one clone per tool."""
    return user_home() / ".llm-prompts"


def tilde(path: Path) -> str:
    """Return ``path`` as ``~/...`` when it is under the user's home directory."""
    try:
        return f"~/{path.relative_to(Path.home())}"
    except ValueError:
        return str(path)


def is_rooted() -> bool:
    """Return whether an install root replaces the user's home directory."""
    return _HOME.is_rooted()


def config_dir() -> Path:
    """Return the llm-prompts config directory under the install root."""
    return _HOME.config_dir()


def data_dir(name: str = "") -> Path:
    """Return ``name`` in the llm-prompts data directory under the install root."""
    return _HOME.tool_dir("data", name)


def state_dir(name: str = "") -> Path:
    """Return ``name`` in the llm-prompts state directory under the install root."""
    return _HOME.tool_dir("state", name)


def live_dir(kind: str, name: str = "") -> Path:
    """Return ``name`` in the user's llm-prompts ``kind`` folder, ignoring any install root."""
    return _HOME.live_dir(kind, name)


def set_root(root: Path) -> None:
    """Use ``root`` as the home directory.

    Args:
        root: Directory to install under.
    """
    _HOME.root = root
