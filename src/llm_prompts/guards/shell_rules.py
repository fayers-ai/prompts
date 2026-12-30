"""Cline-hooks plugin that blocks Docker volume removal and `gh` writes to other people's repos."""

from __future__ import annotations

import logging
from typing import cast

from cline_hooks.core.plugin import HookResult
from cline_hooks.core.vocabulary import PluginScope
from cline_hooks.handlers.commands import CommandRule, ParsedCommand
from fai_core import ToolRole

from .shell.external_repo import external_repo_block
from .shell.nodes import rule_block
from .. import frontends
from ..render.core.features import session_features
from .gate import GatePlugin, guards_active, session_frontend

_VOLUME_MESSAGE = (
    "MUST NOT delete a Docker volume to reset state - it may hold pre-existing data. "
    'MUST delete only the specific test rows, e.g. with `psql -c "DELETE FROM <table> WHERE <condition>"` or `sqlite3 <db> "DELETE ..."`. '
)


def _volume_message() -> str:
    """Return the Docker volume block message, naming the frontend's own ask tool where it has one."""
    name = session_frontend()
    native = frontends.load().get(name)
    ask_tool = native.tool_name(ToolRole.ASK_QUESTION) if native else None
    if ask_tool is None:
        ask_tool = next(
            (
                tool
                for tool, entry in session_features(name)["tools"].items()
                if entry.get("role") == ToolRole.ASK_QUESTION.value
            ),
            None,
        )
    ask = "ask" if ask_tool is None else f"call the `{ask_tool}` tool and ask"
    return f"{_VOLUME_MESSAGE}Where the whole volume must go, MUST {ask} the user to remove it."


def _removes_volumes(cmd: ParsedCommand, _all: list[ParsedCommand]) -> bool:
    """Report `docker compose down` with `-v` or `--volumes`, and `docker volume rm|prune`."""
    compose_down = (
        cmd.name == "docker-compose" or "compose" in cmd.args
    ) and "down" in cmd.args
    return (compose_down and bool({"-v", "--volumes"} & set(cmd.flags))) or (
        "volume" in cmd.args and bool({"rm", "remove", "prune"} & set(cmd.args))
    )


class ShellRules(GatePlugin):
    """Blocks Docker volume removal by its command rules, and `gh` writes outside `work.own_repos`."""

    names_blocked_step = True

    def on_hook(
        self, hook_name: str, *, logger: logging.Logger, **kwargs: object
    ) -> HookResult | None:
        """Block a step that removes a Docker volume or writes to an outside repo, where the guards are active."""
        if hook_name != PluginScope.PRE_SHELL or not guards_active():
            return None
        command = cast("str", kwargs.get("command") or "")
        roots = cast("list[str]", kwargs.get("workspace_roots") or [])
        block = rule_block(command, self.command_rules()) or external_repo_block(
            command, (roots or [""])[0]
        )
        return HookResult(block=block) if block else None

    def command_rules(self) -> list[CommandRule]:
        """Return the rules where the guards are active, else none."""
        if not guards_active():
            return []
        volume_message = _volume_message()
        return [
            CommandRule(
                command="docker", message=volume_message, validator=_removes_volumes
            ),
            CommandRule(
                command="docker-compose",
                message=volume_message,
                validator=_removes_volumes,
            ),
        ]
