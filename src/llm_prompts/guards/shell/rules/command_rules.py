from __future__ import annotations

from cline_hooks.core.plugin import HooksPlugin, hookimpl
from cline_hooks.core.shared.specs import CommandRulesSpec as CommandRulesSpec
from cline_hooks.handlers.commands import CommandRule

from llm_prompts.guards.shell.rules.bare_print import is_bare_print
from llm_prompts.guards.shell.rules.command_checks import (
    _is_standalone,
    build_logs_read as build_logs_read,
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
    _parses_stdin_json_inline,
)


class CommandRulesPlugin(HooksPlugin):
    """Standard shell-safety command rules (rm -f, commit messages, inline JSON scripts)."""

    hookspecs = CommandRulesSpec

    @hookimpl
    def command_rules(self) -> list[CommandRule]:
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
                    message=(
                        "MUST parse JSON in the shell with jq, not an inline python -c or node -e script "
                        "(e.g. `curl -s URL | jq '.field'`)."
                    ),
                    validator=_parses_stdin_json_inline,
                )
                for command in (*_INLINE_SCRIPT_FLAGS, "uv")
            ),
            CommandRule(
                command="true",
                message=(
                    "MUST NOT use `true` as a standalone command. When waiting on a background agent "
                    "or task, MUST end your turn - a completion notification resumes you "
                    "automatically."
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
