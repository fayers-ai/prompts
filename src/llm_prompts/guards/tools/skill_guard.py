from __future__ import annotations

import os
from pathlib import Path
import re
from typing import TYPE_CHECKING, Any, cast

from cline_hooks.core.hook.hook_kwargs import PreToolUseKwargs
from cline_hooks.core.parameters import FileEditParameters
from cline_hooks.core.plugin import HookResult, HooksPlugin
from cline_hooks.core.vocabulary import CanonicalHook, CanonicalTool, PluginScope
from cline_hooks.handlers.commands import (
    ParsedCommand,
    extract_commands,
    is_read_only_git,
    is_tidy_rebase,
    parse_command,
)
from cline_hooks.state.track.skills import (
    command_skills,
    installed_skill_file,
    is_skill_called,
    record_skill,
    required_skills_for,
)

if TYPE_CHECKING:
    from collections.abc import Callable
    import logging


_SETUP_PART = "llm-prompts/setup.md"


def _is_llm_prompts_setup(cmd: ParsedCommand) -> bool:
    """Return True if a command runs `fai-prompts setup` or `fai-prompts install`."""
    return cmd.name == "fai-prompts" and cmd.args[:1] in (["setup"], ["install"])


def _is_contribute_write(cmd: ParsedCommand) -> bool:
    """Return True if a command writes through `fai-prompts contribute`."""
    return cmd.name == "fai-prompts" and cmd.args[:2] in (
        ["contribute", "sync"],
        ["contribute", "update"],
    )


_SHELL_PART_REQUIREMENTS: tuple[tuple[Callable[[ParsedCommand], bool], str], ...] = (
    (is_tidy_rebase, "git-usage/tidy.md"),
    (_is_llm_prompts_setup, _SETUP_PART),
    (_is_contribute_write, "llm-prompts/contribute.md"),
)
_EDIT_PART_REQUIREMENTS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(r"(?:^|/)prompts/[\w-]+/(?:rules|skills|workflows|agents)/"),
        "llm-prompts/edit.md",
    ),
    (re.compile(r"(?:^|/)llm-prompts/config\.toml$"), _SETUP_PART),
)
_GUARDED_PARTS = frozenset(
    {
        *(part for _, part in _SHELL_PART_REQUIREMENTS),
        *(part for _, part in _EDIT_PART_REQUIREMENTS),
    }
)


def _missing(task_id: str, skills: list[str], parts: list[str]) -> list[str]:
    """Return the required skills and installed parts not yet read, in order."""
    keys = [*skills, *(part for part in parts if installed_skill_file(part))]
    return [key for key in dict.fromkeys(keys) if not is_skill_called(task_id, key)]


def _block_message(keys: list[str], action: str) -> str:
    """Return the block naming each missing skill or part, and its installed file."""
    labels = " and ".join(
        f"the `{key}` skill part" if "/" in key else f"the `{key}` skill"
        for key in keys
    )
    message = f"MUST use {labels} before {action}"
    files = [str(file) for key in keys if (file := installed_skill_file(key))]
    return f"{message} - read {' and '.join(files)} first" if files else message


def _block_with_skill_text(
    task_id: str, keys: list[str], action: str, blocking: frozenset[str] = frozenset()
) -> HookResult:
    """Return the block naming each missing skill, with the installed text of each.

    The text is delivered by the block, so each key is recorded as read and a retry
        passes.
    Where every missing key is installed and none is one of the ``blocking`` skills,
    the call runs with the text attached instead.
    """
    files = {key: file for key in keys if (file := installed_skill_file(key))}
    for key in files:
        record_skill(task_id, key)
    texts = {
        key: f"REQUIRED: the `{key}` skill:\n\n{file.read_text()}"
        for key, file in files.items()
    }
    if len(files) == len(keys) and blocking.isdisjoint(keys):
        return HookResult(skills=texts)
    return HookResult(
        block="\n\n".join([_block_message(keys, action), *texts.values()])
    )


def _missing_for_command(
    command: str, task_id: str
) -> tuple[list[str], frozenset[str]]:
    """Return the unread skills and parts a command requires, and blockers."""
    if not command:
        return [], frozenset()
    import bashlex.errors  # type: ignore[import-untyped]

    try:
        parsed = parse_command(command)
    except (bashlex.errors.ParsingError, NotImplementedError):
        return [], frozenset()
    commands = extract_commands(parsed)

    skills = required_skills_for(
        [cmd.name for cmd in commands if not is_read_only_git(cmd)]
    )
    early = required_skills_for([cmd.name for cmd in commands if is_read_only_git(cmd)])
    early_skills = [
        skill for skill in early if skill not in skills and installed_skill_file(skill)
    ]
    parts = [
        part
        for matches, part in _SHELL_PART_REQUIREMENTS
        for cmd in commands
        if matches(cmd)
    ]
    return _missing(task_id, [*skills, *early_skills], parts), frozenset(skills)


def _missing_for_edit(
    tool_name: str, parameters: dict[str, Any], workspace_roots: list[str], task_id: str
) -> tuple[list[str], str]:
    """Return the unread skill parts an edit requires, and the path edited."""
    if tool_name not in {CanonicalTool.EDIT, CanonicalTool.WRITE}:
        return [], ""
    path = FileEditParameters.build(parameters).path
    if not isinstance(path, str) or not path:
        return [], ""
    base = workspace_roots[0] if workspace_roots else os.getcwd()  # ruff: ignore[os-getcwd]
    resolved = os.path.normpath(Path(base) / Path(path).expanduser())
    parts = [
        part for pattern, part in _EDIT_PART_REQUIREMENTS if pattern.search(resolved)
    ]
    return _missing(task_id, [], parts), path


def _pre_shell_guard(logger: logging.Logger, **kwargs: object) -> HookResult | None:
    """Deliver the skill text a shell command requires, blocking where a skill does.

    Args:
        logger: This plugin's hook-scoped child logger.
        **kwargs: The PreShell dispatch kwargs (command, task_id).

    Returns:
        A HookResult with the missing skill text, blocking where a missing skill blocks,
            or None.
    """
    task_id = cast("str", kwargs.get("task_id") or "")
    missing, blocking = _missing_for_command(
        cast("str", kwargs.get("command") or ""), task_id
    )
    if not missing:
        return None
    logger.debug("Delivering the skill or part a shell command requires")
    return _block_with_skill_text(task_id, missing, "running this command", blocking)


def _pre_edit_guard(logger: logging.Logger, **kwargs: object) -> HookResult | None:
    """Deliver the skill part text an edit to a prompt source or config requires.

    Args:
        logger: This plugin's hook-scoped child logger.
        **kwargs: The PreToolUse dispatch kwargs (tool_name, parameters, task_id,
            workspace_roots).

    Returns:
        A HookResult with the missing skill part text, or None.
    """
    kw = PreToolUseKwargs.build(kwargs)
    missing, path = _missing_for_edit(
        kw.tool_name, kw.parameters, kw.workspace_roots, kw.task_id
    )
    if not missing:
        return None
    logger.debug("Delivering the skill part an edit requires")
    return _block_with_skill_text(kw.task_id, missing, f"editing {path}")


def _task_resume_guard(logger: logging.Logger, **kwargs: object) -> HookResult | None:
    """Re-nudge any skill named in this task's recorded block reasons.

    Args:
        logger: This plugin's hook-scoped child logger.
        **kwargs: The TaskResume dispatch kwargs (block_reasons, ...).

    Returns:
        A HookResult carrying the re-nudge note, or None if nothing pends.
    """
    block_reasons = cast("list[str]", kwargs.get("block_reasons") or [])
    guarded = {
        *_GUARDED_PARTS,
        *(skill for skills in command_skills().values() for skill in skills),
    }
    pending_skills = {
        key for reason in block_reasons for key in guarded if f"`{key}`" in reason
    }
    if not pending_skills:
        return None
    skills_list = ", ".join(f"`{s}`" for s in sorted(pending_skills))
    logger.debug("Re-nudged pending skill requirement(s) on task resume")
    return HookResult(
        notes=[
            (
                "REQUIRED: use the "
                f"{skills_list} skill(s) before retrying the blocked command."
            )
        ]
    )


class SkillGuardPlugin(HooksPlugin):
    """Plugin delivering the skill text a command or edit needs."""

    def on_hook(
        self, hook_name: str, *, logger: logging.Logger, **kwargs: object
    ) -> HookResult | None:
        """Dispatch PreShell, PreToolUse and TaskResume events to the skill guards.

        Args:
            hook_name: The hook or plugin-scope name.
            logger: This plugin's hook-scoped child logger.
            **kwargs: Hook-specific keyword arguments.

        Returns:
            A HookResult with a block reason or notes, or None.
        """
        if hook_name == PluginScope.PRE_SHELL:
            return _pre_shell_guard(logger, **kwargs)
        if hook_name == CanonicalHook.PRE_TOOL_USE:
            return _pre_edit_guard(logger, **kwargs)
        if hook_name == CanonicalHook.TASK_RESUME:
            return _task_resume_guard(logger, **kwargs)
        return None
