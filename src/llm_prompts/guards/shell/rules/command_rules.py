from __future__ import annotations

from typing import TYPE_CHECKING, cast

from cline_hooks.core.plugin import HookResult, hookimpl
from cline_hooks.core.shared.specs import CommandRulesSpec as CommandRulesSpec
from cline_hooks.core.vocabulary import PluginScope
from cline_hooks.handlers.commands import CommandRule
from fai_core import FrontendCapability

from llm_prompts import frontends
from llm_prompts.guards.gate import ShellGuard, session_frontend
from llm_prompts.guards.shell.nodes import rule_block
from llm_prompts.guards.shell.rules.bare_print import is_bare_print
from llm_prompts.guards.shell.rules.command_checks import (
    _is_standalone,
    build_logs_read as build_logs_read,
    pipes_side_effect_output,
    read_instead as read_instead,
    reads_piped_build_output as reads_piped_build_output,
    validate_git_commit_ai_tell,
    validate_git_commit_file_message,
    validate_git_commit_message,
    validate_git_commit_pass_claim,
    validate_git_commit_test_name,
)
from llm_prompts.guards.shell.rules.inline_json import (
    _INLINE_SCRIPT_FLAGS,
    INLINE_JSON_MESSAGE,
    _parses_stdin_json_inline,
)
from llm_prompts.render.core.features import session_features

if TYPE_CHECKING:
    import logging


def _wake() -> str:
    """Return the clause saying a completion notification resumes the session, or none.

    The session frontend has to wake on a background completion or on a finished fork.
    """
    name = session_frontend()
    found = frontends.load().get(name)
    wakes = (
        found is not None and FrontendCapability.COMPLETION_WAKES in found.capabilities
    )
    if wakes or "fork-wake" in session_features(name)["features"]:
        return " - a completion notification resumes you automatically."
    return "."


class CommandRulesPlugin(ShellGuard):
    """Standard shell-safety command rules (rm -f, commit messages, inline JSON scripts).

    A step that breaks a rule blocks the call, with the step named in the first line.
    """

    hookspecs = CommandRulesSpec
    # At base the rules ran in the hook handler, where a raising validator crashed
    # the hook and so did not let the call through. Keep that: block, not skip.
    fails_closed = True

    def on_hook(
        self, hook_name: str, *, logger: logging.Logger, **kwargs: object
    ) -> HookResult | None:
        """Block a shell call whose step breaks a command rule, naming the step and saying nothing ran.

        Returns:
            The block, or None where no step breaks a rule.
        """
        if hook_name != PluginScope.PRE_SHELL:
            return None
        block = rule_block(
            cast("str", kwargs.get("command") or ""),
            [rule for rule in self.all_rules() if not rule.top_level_only],
        )
        return HookResult(block=block) if block else None

    @hookimpl
    def command_rules(self) -> list[CommandRule]:
        """Return the rules that apply to top-level calls only.

        The hook handler drops them for nested calls, which plugins cannot tell apart.
        """
        return [rule for rule in self.all_rules() if rule.top_level_only]

    def all_rules(self) -> list[CommandRule]:
        """Return the standard set of command rules.

        Returns:
            Rules for rm -f, git commit messages, inline JSON scripts, and
            standalone true/echo.
        """
        # Update prompts/shared/rules/hooks.md if these command rules change.
        one_line_commit = 'git commit -m "<one line>"'
        return [
            CommandRule(
                command="rm",
                blocked_flags=frozenset({"-f", "--force"}),
                message="rm -f is not allowed. MUST drop -f (rm, or rm -r for a directory).",
            ),
            CommandRule(
                command="git",
                message=f"Commit messages MUST be single-line with no body. MUST run `{one_line_commit}`.",
                validator=validate_git_commit_message,
            ),
            CommandRule(
                command="git",
                message=f"MUST NOT read the commit message from a file (-F, --file). MUST run `{one_line_commit}`.",
                validator=validate_git_commit_file_message,
            ),
            CommandRule(
                command="git",
                message=(
                    "A commit message MUST NOT claim that the build, tests, checks or CI pass. "
                    f"MUST remove the claim and run `{one_line_commit}`."
                ),
                validator=validate_git_commit_pass_claim,
            ),
            CommandRule(
                command="git",
                message=(
                    "A commit message MUST NOT use AI-tell words such as footgun, load-bearing or delve. "
                    f"MUST use plain words and run `{one_line_commit}`."
                ),
                validator=validate_git_commit_ai_tell,
            ),
            CommandRule(
                command="git",
                message=f"A commit message MUST NOT list test names. MUST remove them and run `{one_line_commit}`.",
                validator=validate_git_commit_test_name,
            ),
            *(
                CommandRule(
                    command=command,
                    message=INLINE_JSON_MESSAGE,
                    validator=_parses_stdin_json_inline,
                )
                for command in (*_INLINE_SCRIPT_FLAGS, "uv")
            ),
            *(
                CommandRule(
                    command=command,
                    message=(
                        "MUST NOT pipe a command with side effects (upload, submit, publish, push) "
                        f"into `| {command}`. Redirect it to a `mktemp` path and read that."
                    ),
                    validator=pipes_side_effect_output,
                )
                for command in ("head", "tail", "grep")
            ),
            CommandRule(
                command="true",
                message=(
                    "MUST NOT use `true` as a standalone command. When waiting on a background agent "
                    "or task, MUST end your turn"
                    f"{_wake()}"
                ),
                validator=_is_standalone,
                top_level_only=True,
            ),
            CommandRule(
                command="echo",
                message="MUST NOT use standalone echo. Make the next real call instead, or end your turn.",
                validator=is_bare_print,
                top_level_only=True,
            ),
        ]
