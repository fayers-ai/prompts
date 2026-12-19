"""The gate for every guard: the pi or Claude Code frontend."""

from __future__ import annotations

import fcntl
import functools
import os
from typing import TYPE_CHECKING

from cline_hooks.core.frontend import FRONTEND_ENV_KEY
from cline_hooks.core.plugin import HookResult, HooksPlugin
from cline_hooks.core.vocabulary import PluginScope
from cline_hooks.handlers.commands import extract_commands

from llm_prompts import home

from .shell.nodes import shell_nodes

if TYPE_CHECKING:
    from collections.abc import Callable


_GUARDED_FRONTENDS = frozenset({"pi", "claude-code"})
_AGENT_SHELL_ENV = {"PI_CODING_AGENT": "pi", "CLAUDECODE": "claude-code"}


def frontend_guarded(frontend: str) -> bool:
    """Report whether the guards run in ``frontend``."""
    return frontend in _GUARDED_FRONTENDS


def session_frontend() -> str:
    """Return the frontend the hooks run in.

    That is the hook frontend, else the agent that started the shell.
    """
    started = next(
        (name for key, name in _AGENT_SHELL_ENV.items() if os.environ.get(key)), ""
    )
    return os.environ.get(FRONTEND_ENV_KEY) or started


def guards_active() -> bool:
    """Report whether the guards run: pi or Claude Code, or a shell one started."""
    return frontend_guarded(session_frontend())


def _update_running() -> bool:
    """Report whether another process holds the update lock, as an update does.

    It imports nothing, since the update may have removed the module it would import.
    """
    try:
        with home.update_lock_path().open("rb") as lock_file:
            fcntl.flock(lock_file, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    except OSError:
        return False
    return False


def _skip_mid_update(
    on_hook: Callable[..., HookResult | None],
) -> Callable[..., HookResult | None]:
    """Wrap ``on_hook`` so an ImportError while an update runs skips the plugin."""

    @functools.wraps(on_hook)
    def guarded(
        self: HooksPlugin, hook_name: str, **kwargs: object
    ) -> HookResult | None:
        try:
            return on_hook(self, hook_name, **kwargs)
        except ImportError:
            if not _update_running():
                raise
            name = type(self).__name__
            return HookResult(
                notes=[f"{name} skipped {hook_name}: an update is running."]
            )

    guarded.skips_mid_update = True  # type: ignore[attr-defined]
    return guarded


NOTHING_RAN = (
    " No part of this shell call ran,"
    " including the steps before the blocked command: run them again."
)


def _note_nothing_ran(
    on_hook: Callable[..., HookResult | None],
) -> Callable[..., HookResult | None]:
    """Wrap ``on_hook`` so a block of a chained shell call says none of it ran."""

    @functools.wraps(on_hook)
    def noted(self: HooksPlugin, hook_name: str, **kwargs: object) -> HookResult | None:
        result = on_hook(self, hook_name, **kwargs)
        if result and result.block and hook_name == PluginScope.PRE_SHELL:
            nodes = shell_nodes(str(kwargs.get("command") or ""))
            if nodes is not None and len(extract_commands(nodes)) > 1:
                result.block += NOTHING_RAN
        return result

    return noted


class ShellGuard(HooksPlugin):
    """A guard plugin whose block of a chained shell call says none of it ran."""

    def __init_subclass__(cls, **kwargs: object) -> None:
        super().__init_subclass__(**kwargs)
        if (on_hook := cls.__dict__.get("on_hook")) is not None:
            cls.on_hook = _note_nothing_ran(on_hook)  # type: ignore[method-assign]


class UpdateSafePlugin(HooksPlugin):
    """A plugin that an ImportError while an update reinstalls the package skips."""

    def __init_subclass__(cls, **kwargs: object) -> None:
        super().__init_subclass__(**kwargs)
        if not getattr(cls.on_hook, "skips_mid_update", False):
            cls.on_hook = _skip_mid_update(cls.on_hook)  # type: ignore[method-assign]


class GatePlugin(ShellGuard, UpdateSafePlugin):
    """A guard plugin whose pre-tool exception blocks the call, not skips the guard.

    An ImportError while an update reinstalls the package skips the guard instead.
    """

    fails_closed = True
