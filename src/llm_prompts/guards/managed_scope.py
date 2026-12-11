"""Cline-hooks plugin that blocks core prompt edits naming a tool this setup does not manage."""

from __future__ import annotations

import os
from pathlib import Path
import re
from typing import TYPE_CHECKING, cast

from cline_hooks.core.plugin import HookResult
from cline_hooks.core.vocabulary import CanonicalHook, CanonicalTool

from llm_prompts.config.settings import configured_list
from llm_prompts.render.shipped import shipped

from .gate import GatePlugin, guards_active

if TYPE_CHECKING:
    import logging

_CORE_PROMPTS = ("src", "llm_prompts", "prompts")
_REPLACE_MARK = "======="
_MCP_SERVER = re.compile(r"\bmcp__([A-Za-z0-9-]+)__")
_NPM_PACKAGE = re.compile(
    r"\bnpm:((?:@[\w.-]+/)?[\w.-]+?)(?:@[\w.^~-]+)?(?=[\s\"'`,)\]]|$)"
)
_MESSAGE = (
    "Core prompts may name only the tools this setup ships: {shipped}."
    " They name {names}, which it does not manage."
    " Put a fix for another tool in the user's own config or an overlay."
    " To manage a tool here, add it to `managed` under `[scope]` in config.toml."
)


def _norm(name: str) -> str:
    """Return a tool name lowercased, with `_` as `-` and any npm scope dropped."""
    return name.rpartition("/")[2].lower().replace("_", "-")


def _in_core_prompts(path: str) -> bool:
    """Report whether the path sits under the core ``src/llm_prompts/prompts/``."""
    parts = Path(path).parts
    size = len(_CORE_PROMPTS)
    return any(parts[i : i + size] == _CORE_PROMPTS for i in range(len(parts)))


def _written(diff: str) -> str:
    """Return the text a SEARCH/REPLACE diff writes, without the text it replaces."""
    return diff.partition(_REPLACE_MARK)[2]


def unmanaged(text: str, managed: set[str]) -> list[str]:
    """Return the sorted MCP servers and npm packages in the text that are not in ``managed``."""
    names = {m[1] for m in _MCP_SERVER.finditer(text)}
    names |= {m[1] for m in _NPM_PACKAGE.finditer(text)}
    return sorted(
        name
        for name in names
        if {_norm(name), f"mcp-{_norm(name)}"}.isdisjoint(managed)
    )


# Update prompts/shared/rules/hooks-llm-prompts.md if this guard's behavior changes.
class ManagedScopeGuard(GatePlugin):
    """Blocks a core prompt write that names a tool outside ``shipped()`` and ``[scope] managed``."""

    def on_hook(
        self, hook_name: str, *, logger: logging.Logger, **kwargs: object
    ) -> HookResult | None:
        """Block a write or edit under the core prompts that names an unmanaged tool."""
        if (
            not guards_active()
            or hook_name != CanonicalHook.PRE_TOOL_USE
            or kwargs.get("tool_name") not in {CanonicalTool.WRITE, CanonicalTool.EDIT}
        ):
            return None
        parameters = cast("dict[str, object]", kwargs.get("parameters") or {})
        roots = cast("list[str]", kwargs.get("workspace_roots") or [])
        base = Path(roots[0] if roots else os.getcwd())
        path = str(
            (base / os.path.expanduser(str(parameters.get("path") or ""))).resolve()
        )
        if not _in_core_prompts(path):
            return None
        managed = {_norm(n) for n in [*shipped(), *configured_list("scope.managed")]}
        names = unmanaged(_written(str(parameters.get("diff") or "")), managed)
        if not names:
            return None
        return HookResult(
            block=_MESSAGE.format(
                shipped=", ".join(sorted(managed)), names=", ".join(names)
            )
        )
