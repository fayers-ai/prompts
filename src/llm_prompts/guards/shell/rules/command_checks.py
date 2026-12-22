from __future__ import annotations

from pathlib import Path
import re
from typing import TYPE_CHECKING

from cline_hooks.core.protocol import get_protocol
from cline_hooks.core.vocabulary import CanonicalTool
from cline_hooks.handlers.commands import _split_git_words
from cline_hooks.handlers.guards.ai_tells import find_ai_tells
from cline_hooks.plugins.build_tools import is_build_invocation

if TYPE_CHECKING:
    from cline_hooks.handlers.commands import ParsedCommand


def validate_git_commit_message(cmd: ParsedCommand, _all: list[ParsedCommand]) -> bool:
    """Check if a git commit message contains newlines.

    Returns:
        bool: True if the message is invalid (contains newlines).
    """
    if "commit" not in cmd.args:
        return False

    for flag in cmd.flags:
        if flag in {"-m", "--message"}:
            msg_idx = (
                cmd.flags.index(flag)
                + 1
                + len(
                    [a for a in cmd.args if cmd.args.index(a) < cmd.flags.index(flag)]
                )
            )
            all_words = cmd.args + cmd.flags
            if msg_idx < len(all_words):
                message = all_words[msg_idx]
                return "\n" in message
        elif flag.startswith("--message="):
            message = flag[10:]
            return "\n" in message

    return False


_MESSAGE_FLAG = re.compile(r"-[a-zA-Z]*m")
_INLINE_MESSAGE_FLAG = re.compile(r"-[a-zA-Z]*m(.+)", re.DOTALL)
_CHECK_NOUN = r"(?:tests?|builds?|checks?|ci|lint|type-?check|suite|pipeline)"
_AUXILIARY = r"(?:(?:is|are|was|were|has|have|had|been|now|all|currently|still|already|finally|again)\s+)*"
_DETERMINER = r"(?:the|a|our|this|these|every|both|all)"
_SUCCESS_WORD = r"(?:pass(?:es|ed|ing)?|green|succeed(?:s|ed)?|successful(?:ly)?)"
_PASS_CLAIM = re.compile(
    rf"\s*(?:{_DETERMINER}\s+(?:\w+\s+){{0,2}})?"
    rf"(?:{_CHECK_NOUN}\s+{_AUXILIARY}{_SUCCESS_WORD}|(?:everything|all)\s+{_AUXILIARY}(?:green|passing|passes|passed))"
    r"(?![\w-])",
    re.IGNORECASE,
)
_CLAUSE_BOUNDARY = re.compile(
    r"[:;,()\[\]\n]|[.!?](?=\s|$)|\s[-|/&\u2013\u2014]+\s|&&|\|\|"
)


def _commit_messages(cmd: ParsedCommand) -> list[str]:
    """Return the `-m` and `--message` values of a `git commit`, else an empty list."""
    subcommand, subcommand_words = _split_git_words(cmd.words)
    if subcommand != "commit":
        return []
    messages: list[str] = []
    words = iter(subcommand_words)
    for word in words:
        if word.startswith("--message="):
            messages.append(word.removeprefix("--message="))
        elif word == "--message" or _MESSAGE_FLAG.fullmatch(word):
            messages.append(next(words, ""))
        elif not word.startswith("--") and (
            inline := _INLINE_MESSAGE_FLAG.fullmatch(word)
        ):
            messages.append(inline.group(1))
    return messages


_TEST_NAME = re.compile(
    r"\btest_\w+|\w::test\w*"
    r"|\b(?:it|test|describe)(?:\.\w+)*\s*(?:(?:\([^()]*\)|`[^`]*`)\s*)?\(\s*[\"'`]"
)


def validate_git_commit_test_name(
    cmd: ParsedCommand, _all: list[ParsedCommand]
) -> bool:
    """Check if a git commit message lists a test name.

    Returns:
        bool: True if the message is invalid (contains a test name).
    """
    return any(_TEST_NAME.search(message) for message in _commit_messages(cmd))


def validate_git_commit_pass_claim(
    cmd: ParsedCommand, _all: list[ParsedCommand]
) -> bool:
    """Check if a git commit message claims that the build, tests, checks or CI pass.

    Returns:
        bool: True if the message is invalid (contains a pass claim).
    """
    return any(
        _PASS_CLAIM.match(clause)
        for message in _commit_messages(cmd)
        for clause in _CLAUSE_BOUNDARY.split(message)
    )


def validate_git_commit_ai_tell(cmd: ParsedCommand, _all: list[ParsedCommand]) -> bool:
    """Check if a git commit message uses an AI-tell word.

    Returns:
        bool: True if the message is invalid (contains an AI-tell word).
    """
    return any(find_ai_tells(message) for message in _commit_messages(cmd))


_FILE_MESSAGE_FLAG = re.compile(r"-[^-mCctuS]*F")


def validate_git_commit_file_message(
    cmd: ParsedCommand, _all: list[ParsedCommand]
) -> bool:
    """Check if a git commit reads its message from a file.

    Returns:
        bool: True if the commit uses -F or --file.
    """
    subcommand, subcommand_words = _split_git_words(cmd.words)
    if subcommand != "commit":
        return False
    words = iter(subcommand_words)
    for word in words:
        if word == "--message" or _MESSAGE_FLAG.fullmatch(word):
            next(words, "")
        elif (
            word == "--file"
            or word.startswith("--file=")
            or _FILE_MESSAGE_FLAG.match(word)
        ):
            return True
    return False


_VALUE_SHORT_OPTIONS = {
    "grep": frozenset("efmABCdD"),
    "head": frozenset("nc"),
    "tail": frozenset("ncs"),
}
_PATTERN_OPTIONS = frozenset({"e", "f", "--regexp", "--file"})
_VALUE_LONG_OPTIONS = frozenset(
    {
        "--regexp",
        "--file",
        "--max-count",
        "--after-context",
        "--before-context",
        "--context",
        "--directories",
        "--devices",
        "--lines",
        "--bytes",
        "--sleep-interval",
        "--pid",
    }
)


def _operands(cmd: ParsedCommand) -> list[str]:
    """Return the command's non-option words, less grep's pattern operand unless -e/-f supplied it."""
    value_options = _VALUE_SHORT_OPTIONS.get(cmd.name, frozenset())
    operands: list[str] = []
    has_pattern_option = False
    pending_value = False
    options_ended = False
    for word in cmd.words:
        if pending_value:
            pending_value = False
        elif options_ended or not word.startswith("-") or word == "-":
            operands.append(word)
        elif word == "--":
            options_ended = True
        elif word.startswith("--"):
            name = word.split("=", 1)[0]
            has_pattern_option |= name in _PATTERN_OPTIONS
            pending_value = name in _VALUE_LONG_OPTIONS and "=" not in word
        else:
            for index, char in enumerate(word[1:], start=1):
                if char in value_options:
                    has_pattern_option |= char in _PATTERN_OPTIONS
                    pending_value = index == len(word) - 1
                    break
    return operands[1:] if cmd.name == "grep" and not has_pattern_option else operands


def _file_inputs(cmd: ParsedCommand) -> list[str]:
    """Return the files a command reads: its operands and stdin redirects."""
    return [*_operands(cmd), *cmd.redirect_inputs]


def reads_piped_output(cmd: ParsedCommand) -> bool:
    """Return True when the command reads stdin, not only files."""
    file_inputs = _file_inputs(cmd)
    return not file_inputs or "-" in file_inputs


def reads_piped_build_output(cmd: ParsedCommand) -> bool:
    """Return True when a grep, head or tail command reads a build command's output from stdin."""
    return (
        cmd.name in _VALUE_SHORT_OPTIONS
        and is_build_invocation(cmd.piped_from)
        and reads_piped_output(cmd)
    )


_SIDE_EFFECT_SUBCOMMANDS = {
    "git": frozenset({"push"}),
    "gh": frozenset({"pr create", "pr merge", "release create", "release upload"}),
    "npm": frozenset({"publish"}),
    "pnpm": frozenset({"publish"}),
    "yarn": frozenset({"publish"}),
    "cargo": frozenset({"publish"}),
    "uv": frozenset({"publish"}),
    "twine": frozenset({"upload"}),
    "docker": frozenset({"push"}),
}


def _is_side_effect(cmd: ParsedCommand | None) -> bool:
    """Return True when the command pushes, publishes, uploads or submits something."""
    if cmd is None or cmd.name not in _SIDE_EFFECT_SUBCOMMANDS:
        return False
    if cmd.name == "git":
        subcommand, _ = _split_git_words(cmd.words)
        return subcommand in _SIDE_EFFECT_SUBCOMMANDS["git"]
    operands = [word for word in cmd.words if not word.startswith("-")]
    return any(
        " ".join(operands[: len(known.split())]) == known
        for known in _SIDE_EFFECT_SUBCOMMANDS[cmd.name]
    )


def pipes_side_effect_output(cmd: ParsedCommand, _all: list[ParsedCommand]) -> bool:
    """Return True when a grep, head or tail command reads a side-effect command's output from stdin."""
    return (
        cmd.name in _VALUE_SHORT_OPTIONS
        and _is_side_effect(cmd.piped_from)
        and reads_piped_output(cmd)
    )


def build_logs_read(cmd: ParsedCommand, all_commands: list[ParsedCommand]) -> list[str]:
    """Return each log a build command redirected its output to that a grep, head or tail command reads."""
    if cmd.name not in _VALUE_SHORT_OPTIONS:
        return []
    build_logs = {
        Path(log)
        for build in all_commands
        if is_build_invocation(build)
        for log in build.redirect_outputs
    }
    return [log for log in _file_inputs(cmd) if Path(log) in build_logs]


def _is_standalone(_cmd: ParsedCommand, all_commands: list[ParsedCommand]) -> bool:
    """Return True when the command is the only one (not piped into something else)."""
    return len(all_commands) == 1


def read_instead() -> str:
    """Return how to read a file without a shell filter, in the active frontend's words."""
    protocol = get_protocol()
    if CanonicalTool.READ in protocol.tool_map.values():
        return f"the {protocol.native_tool_name(CanonicalTool.READ)} tool"
    return "`sed -n p <file>`"
