"""Save a copy of a uv tool env before it updates, and put it back."""

from __future__ import annotations

import contextlib
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import tomllib
from typing import TYPE_CHECKING

from llm_prompts.common.jsonfile import write_text_atomic
from llm_prompts.common.python_argv import python_argv

if TYPE_CHECKING:
    from collections.abc import Generator

STARTUP_CHECK = "import llm_prompts.cli, cline_hooks.core.user_install"


_LOCK_AND_RERUN = """
import fcntl, os, sys
lock = sys.argv[1]
try:
    os.makedirs(os.path.dirname(lock), exist_ok=True)
    fd = os.open(lock, os.O_WRONLY | os.O_CREAT | os.O_APPEND)
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
except BlockingIOError:
    sys.exit("An update is running. Rerun this after it ends.")
except OSError as error:
    sys.exit(f"Cannot take the update lock: {error}")
os.set_inheritable(fd, True)
os.execv("/bin/sh", ["sh", sys.argv[2]])
"""

_RECOVER_SCRIPT = """#!/bin/sh
env={env}
copy={copy}
if [ -d "$copy" ]; then
    set -- {copy_python}
elif [ -d "$env" ]; then
    set -- {python}
else
    echo "No saved env at $copy" >&2
    exit 1
fi
if [ -z "$LLM_PROMPTS_RECOVER_LOCKED" ]; then
    LLM_PROMPTS_RECOVER_LOCKED=1 exec "$@" -c {lock_and_rerun} {lock} "$0"
fi
if [ -d "$copy" ]; then
    if [ -e "$env" ]; then
        rm -r "$env" </dev/null || exit 1
    fi
    mv "$copy" "$env" || exit 1
fi
{links}if [ -n "$unlinked" ]; then
    echo "Restored $env, but could not link its scripts" >&2
    exit 1
fi
{python} -c {check} || {{
    echo "Restored $env, but it cannot start" >&2
    exit 1
}}
echo "Restored $env"
"""


def entrypoint_paths(env_dir: Path) -> list[Path]:
    """Return where the env's receipt says its scripts are installed."""
    try:
        entrypoints = (
            tomllib.loads((env_dir / "uv-receipt.toml").read_text(encoding="utf-8"))
            .get("tool", {})
            .get("entrypoints", [])
        )
        return [Path(e["install-path"]) for e in entrypoints if "install-path" in e]
    except (OSError, ValueError, KeyError):
        return []


def recover_script(env_dir: Path) -> Path | None:
    """Return where llm-prompts-recover goes, next to the env's scripts."""
    paths = entrypoint_paths(env_dir)
    return paths[0].with_name("llm-prompts-recover") if paths else None


def write_recover_script(env_dir: Path, snapshot: Path) -> None:
    """Write llm-prompts-recover next to the env's scripts.

    The script restores the env's last-good copy.
    """
    from llm_prompts.tools import auto_update

    if (script := recover_script(env_dir)) is None:
        return
    write_text_atomic(
        script,
        _RECOVER_SCRIPT.format(
            env=shlex.quote(str(env_dir)),
            copy=shlex.quote(str(snapshot)),
            copy_python=shlex.join(python_argv(snapshot / "bin" / "python")),
            lock_and_rerun=shlex.quote(_LOCK_AND_RERUN),
            lock=shlex.quote(str(auto_update.lock_path())),
            links="".join(
                f"ln -sfn {shlex.quote(str(env_dir / 'bin' / path.name))} "
                f"{shlex.quote(str(path))} && [ -L {shlex.quote(str(path))} ] "
                f"&& [ -e {shlex.quote(str(path))} ] "
                "|| unlinked=1\n"
                for path in entrypoint_paths(env_dir)
            ),
            python=shlex.join(python_argv(env_dir / "bin" / "python")),
            check=shlex.quote(STARTUP_CHECK),
        ),
        mode=0o755,
    )


def in_use_path(snapshot: Path) -> Path:
    """Return the file that marks a saved copy as the one an update in progress uses."""
    return snapshot.with_name(f"{snapshot.name}.in-use")


def trash_path(path: Path) -> Path:
    """Return where a directory moves before it is deleted."""
    return path.with_name(f"{path.name}.trash")


def discard(path: Path) -> None:
    """Delete a directory, first renaming it to its trash path.

    A cut-short delete then leaves no copy under its name.
    """
    trash = trash_path(path)
    shutil.rmtree(trash, ignore_errors=True)
    with contextlib.suppress(OSError):
        path.rename(trash)
    shutil.rmtree(trash, ignore_errors=True)


def _link_or_copy(source: str, destination: str) -> None:
    """Hard link a file, copying it where linking fails.

    The uv receipt is always copied, because uv rewrites it in place.
    """
    if Path(source).name != "uv-receipt.toml":
        try:
            os.link(source, destination)
        except OSError:
            pass
        else:
            return
    shutil.copy2(source, destination)


def link_copy(source: Path, destination: Path) -> None:
    """Replace a directory with a copy of another, hard linking its files."""
    shutil.rmtree(destination, ignore_errors=True)
    shutil.copytree(source, destination, symlinks=True, copy_function=_link_or_copy)


def clone_or_self(directory: Path) -> Path:
    """Return a hard-linked clone of a directory, or itself where cloning fails."""
    clone = directory.with_name(f"{directory.name}.partial")
    try:
        link_copy(directory, clone)
    except OSError:
        shutil.rmtree(clone, ignore_errors=True)
        return directory
    return clone


_SAVED_ENV_MARKER = "# llm-prompts: runs the saved env while the env updates"

_SAVED_ENV_SCRIPT = """#!/bin/sh
{marker}
env={copy}
[ -d "$env" ] || env={env}
exec "$env/bin/python" "$env/bin/"{name} "$@"
"""


def _runs_saved_env(path: Path) -> bool:
    """Return whether a script is one that runs the saved env."""
    try:
        with path.open("rb") as file:
            return _SAVED_ENV_MARKER.encode() in file.read(256)
    except OSError:
        return False


def saved_env_problem(env_dir: Path) -> str | None:
    """Return which receipt script still runs the saved env, or None if none does."""
    return next(
        (
            f"{path} still runs the saved env"
            for path in entrypoint_paths(env_dir)
            if _runs_saved_env(path)
        ),
        None,
    )


def run_scripts_from(env_dir: Path, snapshot: Path) -> None:
    """Point each receipt script at the saved copy while uv rebuilds the env."""
    for path in entrypoint_paths(env_dir):
        if not (snapshot / "bin" / path.name).is_file():
            continue
        partial = path.with_name(f".{path.name}.partial")
        with contextlib.suppress(OSError):
            partial.write_text(
                _SAVED_ENV_SCRIPT.format(
                    marker=_SAVED_ENV_MARKER,
                    copy=shlex.quote(str(snapshot)),
                    env=shlex.quote(str(env_dir)),
                    name=shlex.quote(path.name),
                ),
                encoding="utf-8",
            )
            partial.chmod(0o755)
            partial.replace(path)


def relink_entrypoints(env_dir: Path) -> None:
    """Link each receipt script back to the env.

    Only a missing script, or one that runs the saved copy, is linked.
    """
    for path in entrypoint_paths(env_dir):
        script = env_dir / "bin" / path.name
        if script.exists() and (not path.exists() or _runs_saved_env(path)):
            partial = path.with_name(f".{path.name}.partial")
            with contextlib.suppress(OSError):
                partial.unlink(missing_ok=True)
                partial.symlink_to(script)
                partial.replace(path)


@contextlib.contextmanager
def scripts_kept_in_place(env_dir: Path) -> Generator[None]:
    """Point the env's receipt at unused script paths while uv rebuilds the env.

    uv deletes the scripts a receipt lists before it rebuilds the env, then
    replaces the scripts in place. A receipt uv did not rewrite gets its
    scripts back, and a script the new receipt drops is deleted.
    """
    receipt = env_dir / "uv-receipt.toml"
    old = entrypoint_paths(env_dir)
    unused = {path: path.with_name(f".{path.name}.updating") for path in old}
    try:
        text = moved = receipt.read_text(encoding="utf-8")
        for path, aside in unused.items():
            moved = moved.replace(f'"{path}"', f'"{aside}"')
        receipt.write_text(moved, encoding="utf-8")
    except OSError:
        yield
        return
    try:
        yield
    finally:
        new = entrypoint_paths(env_dir)
        if set(unused.values()) & set(new) and env_dir.is_dir():
            with contextlib.suppress(OSError):
                receipt.write_text(text, encoding="utf-8")
        elif new:
            for path in set(old) - set(new):
                if _runs_saved_env(path) or (
                    path.is_symlink() and path.readlink().is_relative_to(env_dir)
                ):
                    path.unlink(missing_ok=True)


def run_keeping_scripts(
    env_dir: Path, cmd: list[str]
) -> subprocess.CompletedProcess[str]:
    """Return the result of a uv command run with the env's scripts kept in place."""
    with scripts_kept_in_place(env_dir):
        return subprocess.run(cmd, check=False, capture_output=True, text=True)
