"""Warn about overlay files that use a template name this package no longer defines.

Delete this module and its call to drop the warnings.
"""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING

from jinja2 import TemplateSyntaxError, meta

from llm_prompts.common.console import log
from llm_prompts.render.template import _JINJA_ENV, _read_text

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path

_VARS_FILE = "vars.json"
_REMOVED = re.compile(
    r"TOOL_\w+|RULE_FILES|ACTION_NO_NARRATE|PLAN_MODE(_RESPOND_TOOL)?|ACT_MODE"
    r"|TASK_PROGRESS|CODEX_REVIEW_PROFILE|agent"
    r"|guards_active|has_work_tool|has_tool|CompactNow"
)


def warn(overlay_dirs: Iterable[Path]) -> None:
    """Log one warning for each overlay file that uses a removed template name.

    Args:
        overlay_dirs: Overlay prompts directories.
    """
    for overlay in overlay_dirs:
        own: set[str] = set()
        for path in sorted(overlay.glob(f"*/{_VARS_FILE}")):
            own.update(json.loads(_read_text(path)))
            log(
                "warn",
                f"{path}: {_VARS_FILE} is no longer read - "
                "write its values in the files that use them",
            )
        for path in sorted(overlay.glob("*/*/**/*.md")):
            try:
                tree = _JINJA_ENV.parse(_read_text(path))
            except TemplateSyntaxError:
                continue
            names = sorted(
                name
                for name in meta.find_undeclared_variables(tree)
                if name in own - {"AGENT"} or _REMOVED.fullmatch(name)
            )
            if names:
                log(
                    "warn",
                    f"{path}: template names no longer defined: {', '.join(names)} - "
                    "replace them, as this file installs wrong or not at all",
                )
