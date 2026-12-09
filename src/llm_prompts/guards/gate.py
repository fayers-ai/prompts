"""The gate for every guard: the pi frontend."""

from __future__ import annotations

import fcntl
import functools
import os
from typing import TYPE_CHECKING

from cline_hooks.core.frontend import FRONTEND_ENV_KEY
from cline_hooks.core.plugin import HookResult, HooksPlugin

from llm_prompts import home

if TYPE_CHECKING:
    from collections.abc import Callable


def guards_active() -> bool:
    """Report whether the guards run: the pi frontend, or a shell that pi started."""
    in_pi = "pi" if os.environ.get("PI_CODING_AGENT") else ""
    return (os.environ.get(FRONTEND_ENV_KEY) or in_pi) == "pi"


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
    """Wrap ``on_hook`` so an ImportError while an update runs skips the guard."""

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

    return guarded


class GatePlugin(HooksPlugin):
    """A guard plugin whose pre-tool exception blocks the call, not skips the guard.

    An ImportError while an update reinstalls the package skips the guard instead.
    """

    fails_closed = True

    def __init_subclass__(cls, **kwargs: object) -> None:
        super().__init_subclass__(**kwargs)
        if (on_hook := cls.__dict__.get("on_hook")) is not None:
            cls.on_hook = _skip_mid_update(on_hook)  # type: ignore[method-assign]
