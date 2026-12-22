"""The gate for every guard: a frontend that can stop a tool call."""

from __future__ import annotations

import fcntl
import functools
import os
from typing import TYPE_CHECKING

from cline_hooks.core.frontend import FRONTEND_ENV_KEY
from cline_hooks.core.plugin import HookResult, HooksPlugin
from cline_hooks.core.vocabulary import PluginScope
from fai_core import FrontendCapability

from llm_prompts import frontends, home

from .shell.nodes import blocked_prefix, command_steps

if TYPE_CHECKING:
    from collections.abc import Callable


def frontend_guarded(frontend: str) -> bool:
    """Report whether the guards run in ``frontend``."""
    found = frontends.load().get(frontend)
    return (
        found is not None and FrontendCapability.TOOL_CALL_GUARDS in found.capabilities
    )


def _agent_shell_env() -> dict[str, str]:
    """Map each shell variable a frontend sets to the name of that frontend."""
    return {
        frontend.shell_env: name
        for name, frontend in frontends.load().items()
        if frontend.shell_env
    }


def __getattr__(name: str) -> dict[str, str]:
    if name == "_AGENT_SHELL_ENV":
        return _agent_shell_env()
    raise AttributeError(name)


def session_frontend() -> str:
    """Return the frontend the hooks run in.

    That is the hook frontend, else the agent that started the shell.
    """
    started = next(
        (name for key, name in _agent_shell_env().items() if os.environ.get(key)),
        "",
    )
    return os.environ.get(FRONTEND_ENV_KEY) or started


def guards_active() -> bool:
    """Report whether the guards run in the session frontend."""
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


def _blocks_alone(
    on_hook: Callable[..., HookResult | None],
    plugin: HooksPlugin,
    hook_name: str,
    kwargs: dict[str, object],
    reported: str,
) -> bool:
    """Report whether the guard blocks ``kwargs`` with the ``reported`` message.

    A raise counts as no. A different block message counts as no too.
    """
    try:
        alone = on_hook(plugin, hook_name, **kwargs)
    except Exception:
        return False
    if not (alone and alone.block):
        return False
    return reported.startswith(alone.block) or alone.block.startswith(reported)


def _blocked_prefix(
    on_hook: Callable[..., HookResult | None],
    plugin: HooksPlugin,
    hook_name: str,
    kwargs: dict[str, object],
    reported: str,
) -> str:
    """Return the first-line text for a block: the blocked step, and that nothing ran.

    A guard with `names_blocked_step` has no side effects.
    Each step of a chained call is run through it alone to find the blocker.
    Other guards name the step only for a call of one step.
    """
    steps = command_steps(str(kwargs.get("command") or ""))
    named = steps[0][1] if len(steps) == 1 else None
    if len(steps) > 1 and getattr(plugin, "names_blocked_step", False):
        named = next(
            (
                text
                for _, text in steps
                if _blocks_alone(
                    on_hook, plugin, hook_name, {**kwargs, "command": text}, reported
                )
            ),
            None,
        )
    return blocked_prefix(named, len(steps))


def _note_nothing_ran(
    on_hook: Callable[..., HookResult | None],
) -> Callable[..., HookResult | None]:
    """Wrap ``on_hook`` so a shell block names the blocked step and says nothing ran."""

    @functools.wraps(on_hook)
    def noted(self: HooksPlugin, hook_name: str, **kwargs: object) -> HookResult | None:
        result = on_hook(self, hook_name, **kwargs)
        if (
            result
            and result.block
            and not result.block.startswith(("Blocked step:", "Blocked. "))
            and hook_name == PluginScope.PRE_SHELL
        ):
            result.block = (
                _blocked_prefix(on_hook, self, hook_name, kwargs, result.block)
                + result.block
            )
        return result

    return noted


class ShellGuard(HooksPlugin):
    """A guard plugin whose block of a shell call says none of it ran."""

    names_blocked_step = False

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
