"""Run the hook binary on a pi pre-tool event, as the pi bridge sends it."""

from __future__ import annotations

import contextlib
import io
import json
import logging
import os
import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from collections.abc import Callable, Generator
    from pathlib import Path
    from types import ModuleType


_RECORD = """\
import sys
from pathlib import Path
from llm_prompts.guards.receipts import REVIEW_SCOPED, REVIEWED, record_review
for command in (REVIEW_SCOPED, REVIEWED):
    assert record_review(Path(sys.argv[1]), command) == 0
"""


def use_fresh_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Point the hook's home, config, data and state directories under `tmp_path`."""
    for name, folder in [
        ("HOME", "home"),
        ("PI_CODING_AGENT_DIR", "agent"),
        ("XDG_CONFIG_HOME", "config"),
        ("XDG_DATA_HOME", "data"),
        ("XDG_STATE_HOME", "state"),
    ]:
        monkeypatch.setenv(name, str(tmp_path / folder))


def _clear_caches() -> None:
    """Clear every `cache_clear`-able cache in the hook and llm-prompts modules."""
    for name, module in list(sys.modules.items()):
        if name.split(".")[0] not in {"cline_hooks", "llm_prompts"}:
            continue
        for value in list(vars(module).values()):
            if callable(getattr(value, "cache_clear", None)):
                value.cache_clear()


def _real_dir(home: ModuleType, name: str) -> Callable[[str], Path]:
    """Return the real `home` function for the `name` directory."""
    kind = name.removesuffix("_dir")

    def directory(file: str = "") -> Path:
        path: Path = home._HOME.tool_dir(kind, file)  # ruff: ignore[private-member-access]
        return path

    return directory


def _run_in_process(
    stdin: str, env: dict[str, str]
) -> subprocess.CompletedProcess[str]:
    """Run one hook event in this process, isolating env, stdin, output and logging.

    Returns:
        The outcome, shaped as the finished hook process.
    """
    from cline_hooks import _main, server  # ruff: ignore[import-private-name]
    from cline_hooks.core import protocol

    from llm_prompts import home

    out, err = io.StringIO(), io.StringIO()
    saved_dirs = {
        name: vars(home)[name] for name in ("config_dir", "data_dir", "state_dir")
    }
    for name in saved_dirs:
        setattr(home, name, _real_dir(home, name))
    saved_env = dict(os.environ)
    saved_handlers = logging.root.handlers[:]
    saved_level = logging.root.level
    saved_pids = server._served_agent_pid[:]  # ruff: ignore[private-member-access]
    saved_protocol = protocol._active_protocol  # ruff: ignore[private-member-access]
    os.environ.clear()
    os.environ.update(env)
    server._served_agent_pid[:] = [os.getpid()]  # ruff: ignore[private-member-access]
    logging.root.handlers.clear()
    _clear_caches()
    code = 0
    try:
        with (
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
            unittest_stdin(stdin),
        ):
            try:
                _main._configure_logging()  # ruff: ignore[private-member-access]
                _main._run_hook()  # ruff: ignore[private-member-access]
            except SystemExit as error:
                code = _exit_code(error, err)
    finally:
        for handler in logging.root.handlers:
            handler.close()
        logging.root.handlers[:] = saved_handlers
        logging.root.setLevel(saved_level)
        server._served_agent_pid[:] = saved_pids  # ruff: ignore[private-member-access]
        protocol._active_protocol = saved_protocol  # ruff: ignore[private-member-access]
        os.environ.clear()
        os.environ.update(saved_env)
        for name, function in saved_dirs.items():
            setattr(home, name, function)
        _clear_caches()
    return subprocess.CompletedProcess([], code, out.getvalue(), err.getvalue())


def _exit_code(error: SystemExit, err: io.StringIO) -> int:
    if error.code is None:
        return 0
    if isinstance(error.code, int):
        return error.code
    print(error.code, file=err)
    return 1


@contextlib.contextmanager
def unittest_stdin(text: str) -> Generator[None]:
    """Replace `sys.stdin` with `text` for the block."""
    saved = sys.stdin
    sys.stdin = io.StringIO(text)
    try:
        yield
    finally:
        sys.stdin = saved


def pi_call(
    tool_name: str,
    tool_input: dict[str, object],
    cwd: Path,
    env: dict[str, str] | None = None,
    *,
    real_process: bool = False,
) -> subprocess.CompletedProcess[str]:
    """Run the hook on a pi `tool_call` event, as the pi bridge does.

    The hook runs in this process, or in a `python -m cline_hooks` process
    where `real_process` is set.

    Returns:
        The finished hook, as a completed process.
    """
    payload: dict[str, object] = {
        "hook_event_name": "tool_call",
        "tool_name": tool_name,
        "tool_input": tool_input,
        "cwd": str(cwd),
        "session_id": "s",
    }
    return hook_call(
        payload,
        {**os.environ, "CLINE_HOOKS_FRONTEND": "pi", **(env or {})},
        real_process=real_process,
    )


def hook_call(
    payload: dict[str, object], env: dict[str, str], *, real_process: bool = False
) -> subprocess.CompletedProcess[str]:
    """Run the hook on one event, in this process or in a real hook process.

    Returns:
        The finished hook, as a completed process.
    """
    stdin = json.dumps(payload) + "\n"
    if not real_process:
        return _run_in_process(stdin, env)
    return subprocess.run(
        [sys.executable, "-m", "cline_hooks"],
        input=stdin,
        # PYTHONPATH can expose another install's overlay plugins to the hook.
        env={k: v for k, v in env.items() if k != "PYTHONPATH"},
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def shell_call(
    command: str,
    cwd: Path,
    env: dict[str, str] | None = None,
    *,
    real_process: bool = False,
) -> subprocess.CompletedProcess[str]:
    """Run the hook binary on a pi `tool_call` event for a bash command.

    Returns:
        The finished hook process.
    """
    return pi_call("bash", {"command": command}, cwd, env, real_process=real_process)


def record_review(repo: Path, session: str = "") -> None:
    """Store both pr-review receipts for the repo's diff, from the pi ``session``."""
    env = {**os.environ, "PI_SESSION_ID": session} if session else None
    subprocess.run([sys.executable, "-c", _RECORD, str(repo)], check=True, env=env)


def assert_blocked(run: subprocess.CompletedProcess[str], reason: str) -> None:
    """Fail unless the run blocked: exit 2, the reason on stderr, no note on stdout."""
    if (run.returncode, run.stdout) != (2, "") or reason not in run.stderr:
        pytest.fail(f"expected a block naming {reason!r}, got {run!r}")
