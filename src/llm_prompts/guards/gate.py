"""The gate for every guard: the pi frontend."""

from __future__ import annotations

import os

from cline_hooks.core.frontend import FRONTEND_ENV_KEY
from cline_hooks.core.plugin import HooksPlugin


def guards_active() -> bool:
    """Report whether the guards run: the pi frontend."""
    return os.environ.get(FRONTEND_ENV_KEY) == "pi"


class GatePlugin(HooksPlugin):
    """A guard plugin whose exception on a pre-tool hook blocks the call instead of skipping the guard."""

    fails_closed = True
