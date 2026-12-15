"""Cline-hooks plugin that makes an agent read a skill, rule or workflow file in full before it filters one."""

from __future__ import annotations

import dataclasses
import glob
import logging
import os
from pathlib import Path
import shlex
from typing import TYPE_CHECKING, cast

from cline_hooks.core.plugin import HookResult
from cline_hooks.core.state import PluginStateStore
from cline_hooks.core.vocabulary import CanonicalHook, CanonicalTool, PluginScope
from cline_hooks.handlers.commands import ParsedCommand, extract_commands
from cline_hooks.handlers.search_scope import effective_cwd

from ..hooks.skill_injection import _skill_block
from ..render.manifest import read_manifest
from .gate import GatePlugin, guards_active

if TYPE_CHECKING:
    from collections.abc import Iterator

READ_CAP_LINES = 2000
READ_CAP_BYTES = 50 * 1024
_RULE_FILES = frozenset({"SKILL.md", "AGENTS.md", "CLAUDE.md"})
_RULE_DIRS = frozenset({"rules", "workflows"})
_SKILL_PART_DEPTH = 3
_SHELL_READERS = frozenset(
    {
        "cat",
        "grep",
        "rg",
        "head",
        "tail",
        "sed",
        "awk",
        "less",
        "more",
        "nl",
        "bat",
        "tac",
        "cut",
    }
)
_SEARCHERS = frozenset({"grep", "rg"})
_PATTERN_READERS = _SEARCHERS | {"sed", "awk"}
_PATTERN_FLAGS = frozenset({"-e", "-f", "--regexp", "--file", "--expression"})
_NO_CONTENT_FLAGS = frozenset(
    {"--files-with-matches", "--files-without-match", "--count", "--quiet"}
)
_NO_CONTENT_LETTERS = {"grep": frozenset("lLcq"), "rg": frozenset("lcq")}
_AGENT_ROOTS = frozenset(
    {".pi", ".claude", ".clinerules", ".codex", ".kiro", ".gemini", ".agents"}
)


@dataclasses.dataclass
class _Reads:
    """The last line read in order from line 1 per file path, and the paths read or written in full."""

    covered: dict[str, int] = dataclasses.field(default_factory=dict)
    full: list[str] = dataclasses.field(default_factory=list)

    def mark_full(self, key: str) -> None:
        """Record a path as read in full, so later edits that add lines keep it read."""
        if key not in self.full:
            self.full.append(key)


_store = PluginStateStore("full-reads.json", _Reads)


def _installed_rule_dirs() -> set[Path]:
    """Return each agent's installed rules and workflows directory."""
    from ..install import _get_dirs

    return {
        dest.resolve()
        for dests in _get_dirs().values()
        for kind, dest in dests.items()
        if kind in _RULE_DIRS
    }


def _is_guarded(path: Path) -> bool:
    """Report a skill file, a skill part, or a rule or workflow file."""
    if path.suffix != ".md" or not path.is_file():
        return False
    if path.name in _RULE_FILES:
        return True
    if path.parent.name in _RULE_DIRS and _AGENT_ROOTS & {*path.parts}:
        return True
    if path.parent in _installed_rule_dirs():
        return True
    return any(
        (parent / "SKILL.md").is_file() for parent in path.parents[:_SKILL_PART_DEPTH]
    )


def _missing_in_skill(path: Path) -> str | None:
    """Return a block message listing the files of the skill directory a missing `path` is in."""
    if path.suffix != ".md" or path.exists():
        return None
    parent = path.parent
    if not (parent / "SKILL.md").is_file():
        return None
    files = sorted(
        str(file.relative_to(parent)) for file in parent.rglob("*") if file.is_file()
    )
    return f"{path} does not exist. Name only a file the skill or its result lists. {parent} holds: {', '.join(files)}."


def _needs_full_read(cmd: ParsedCommand, path: Path, full: list[str], cwd: str) -> bool:
    """Report a guarded file the shell reader names that was not yet read in full."""
    return (
        str(path) not in full
        and _is_guarded(path)
        and not (cmd.name in _SEARCHERS and _is_loaded(path, cwd))
    )


def _is_loaded(path: Path, cwd: str) -> bool:
    """Report an AGENTS.md or CLAUDE.md above the working directory, or a skill injected at session start."""
    if path.name == "SKILL.md":
        return (
            str(path) in read_manifest().get("pi", {}).get("files", [])
            and _skill_block(path.parent) is not None
        )
    return path.name in _RULE_FILES and path.parent in {
        Path(cwd).resolve(),
        *Path(cwd).resolve().parents,
    }


def _within_caps(*paths: Path) -> bool:
    """Report files whose joint output one uncapped read returns whole."""
    try:
        lines = [
            line
            for path in paths
            for line in path.read_text(errors="replace").splitlines(keepends=True)
        ]
    except OSError:
        return False
    return _capped_end(lines, 1) >= len(lines)


def _expand(arg: str, base: str) -> list[Path]:
    """Return the resolved paths a shell argument names, with globs expanded."""
    matches = glob.glob(os.path.expanduser(arg), root_dir=base) or [arg]
    return [Path(base, match).resolve() for match in matches]


def _capped_end(lines: list[str], start: int) -> int:
    """Return the last line one uncapped read from `start` returns, under the read tool's line and byte caps."""
    size = 0
    for number, line in enumerate(lines[start - 1 : start - 1 + READ_CAP_LINES], start):
        size += len(line.encode())
        if size > READ_CAP_BYTES:
            return max(number - 1, start)
    return min(len(lines), start - 1 + READ_CAP_LINES)


def _message(path: Path, covered: int) -> str:
    """Return the block message for a partial read or shell filter of `path`."""
    resume = f" from line {covered + 1}" if covered else ""
    return (
        f"MUST read {path} in full before following or filtering it: a skill, rule or workflow read in part loses detail. "
        f"Read it with the read tool{resume}, without a limit, and continue each capped read from the next line."
    )


def _check_read(
    task_id: str, path: Path, start: int, end: int | None
) -> HookResult | None:
    """Block a read that skips lines not yet read or stops early on a file under the read cap, else record it."""
    lines = path.read_text(errors="replace").splitlines(keepends=True)
    key = str(path)

    def apply(state: _Reads) -> HookResult | None:
        covered = state.covered.get(key, 0)
        if key in state.full:
            return None
        over_cap = (
            len(lines) > READ_CAP_LINES
            or sum(len(line.encode()) for line in lines) > READ_CAP_BYTES
        )
        if start > covered + 1 or (
            end is not None and end < len(lines) and not over_cap
        ):
            if not over_cap:
                state.mark_full(key)
                return HookResult(notes=[_delivered(path)])
            return HookResult(block=_message(path, covered))
        state.covered[key] = max(
            covered, min(end or len(lines), _capped_end(lines, start))
        )
        if state.covered[key] >= len(lines):
            state.mark_full(key)
        return None

    return _store.update(task_id, apply)


def _named_paths(
    commands: list[ParsedCommand], cwd: str
) -> Iterator[tuple[ParsedCommand, Path]]:
    """Yield each file a shell reader names, with its command."""
    for index, cmd in enumerate(commands):
        if cmd.name not in _SHELL_READERS or (
            cmd.name in _SEARCHERS and _shows_no_content(cmd.name, cmd.flags)
        ):
            continue
        base = effective_cwd(commands, index, cwd)
        for arg in [*_file_args(cmd), *cmd.redirect_inputs]:
            for path in _expand(arg, base):
                yield cmd, path


def _check_shell(task_id: str, command: str, cwd: str) -> HookResult | None:
    """Block a shell reader of a skill, rule or workflow file not yet read in full."""
    import bashlex  # type: ignore[import-untyped]
    import bashlex.errors  # type: ignore[import-untyped]

    try:
        commands = extract_commands(bashlex.parse(command))
    except (bashlex.errors.ParsingError, NotImplementedError):
        return None
    reads = _store.get(task_id)
    covered = reads.covered
    unread: list[tuple[ParsedCommand, Path]] = []
    for cmd, path in _named_paths(commands, cwd):
        if message := _missing_in_skill(path):
            return HookResult(block=message)
        if _needs_full_read(cmd, path, reads.full, cwd):
            unread.append((cmd, path))
    if not unread:
        return None
    paths = list(dict.fromkeys(path for _, path in unread))
    if _is_lone_full_cat(commands, unread, cwd):
        _store.update(task_id, lambda state: _mark_all_full(state, paths))
        return None
    rewritten = _rewrite_as_full_reads(command, commands, unread)
    if rewritten is not None:
        _store.update(task_id, lambda state: _mark_all_full(state, paths))
        return HookResult(updated_input={"command": rewritten})
    return _deliver(task_id, paths, covered)


def _deliver(task_id: str, paths: list[Path], covered: dict[str, int]) -> HookResult:
    """Hand over the paths' text as notes, or block on the paths too large to hand over."""
    delivered = _fitting(paths)
    _store.update(task_id, lambda state: _mark_all_full(state, delivered))
    if delivered == paths:
        return HookResult(notes=[_delivered(path) for path in paths])
    return HookResult(
        block="\n\n".join(
            _message(path, covered.get(str(path), 0))
            if path not in delivered
            else _delivered(path)
            for path in paths
        )
    )


def _fitting(paths: list[Path]) -> list[Path]:
    """Return the paths, in order, whose joint text fits in one uncapped read."""
    fitting: list[Path] = []
    for path in paths:
        if _within_caps(*fitting, path):
            fitting.append(path)
    return fitting


def _delivered(path: Path) -> str:
    """Return the text that hands over a guarded file in full, so the file counts as read."""
    return (
        f"The full text of {path} follows, as a filter alone does not read it in full:\n\n"
        f"{path.read_text(errors='replace')}"
    )


def _is_lone_full_cat(
    commands: list[ParsedCommand], unread: list[tuple[ParsedCommand, Path]], cwd: str
) -> bool:
    """Report a line of one flagless `cat`, after any `cd`, whose files all fit in one shell output."""
    readers = [cmd for cmd in commands if cmd.name != "cd"]
    if len(readers) != 1 or readers[0].name != "cat":
        return False
    cat = readers[0]
    if cat.redirect_inputs or cat.redirect_outputs or cat.flags:
        return False
    if any(other is not cat for other, _ in unread):
        return False
    base = effective_cwd(commands, commands.index(cat), cwd)
    return _within_caps(*(path for arg in cat.args for path in _expand(arg, base)))


def _file_args(cmd: ParsedCommand) -> list[str]:
    """Return the arguments that name files, leaving out a leading pattern or script."""
    skips_pattern = cmd.name in _PATTERN_READERS and not _PATTERN_FLAGS & {*cmd.flags}
    return cmd.args[1:] if skips_pattern else cmd.args


def _swappable(
    cmd: ParsedCommand,
    path: Path,
    commands: list[ParsedCommand],
    unread: list[tuple[ParsedCommand, Path]],
) -> bool:
    """Report a partial read of one whole file that `cat` can replace without changing the rest of the line."""
    return not (
        cmd.name == "cat"
        or cmd.name in _SEARCHERS
        or len(_file_args(cmd)) != 1
        or (cmd.name == "sed" and _edits_in_place(cmd.flags))
        or not _within_caps(path)
        or cmd.redirect_inputs
        or cmd.redirect_outputs
        or any(other.piped_from is cmd for other in commands)
        or sum(cmd is other for other, _ in unread) > 1
        or not cmd.args
        or glob.has_magic(cmd.args[-1])
        or Path(cmd.args[-1]).name != path.name
    )


def _edits_in_place(flags: list[str]) -> bool:
    """Report sed options that write the file instead of printing it."""
    return any(
        flag.startswith("--in-place")
        or (flag[:1] == "-" and flag[1:2] != "-" and "i" in flag[1:])
        for flag in flags
    )


def _mark_all_full(state: _Reads, paths: list[Path]) -> None:
    """Record each path as read in full."""
    for path in paths:
        state.mark_full(str(path))


def _rewrite_as_full_reads(
    command: str,
    commands: list[ParsedCommand],
    unread: list[tuple[ParsedCommand, Path]],
) -> str | None:
    """Replace each partial read with `cat` of its file, or return None where one cannot be swapped alone."""
    spans: list[tuple[int, int, str]] = []
    for cmd, path in unread:
        if not _swappable(cmd, path, commands, unread):
            return None
        end = cmd.word_ends[-1] if cmd.word_ends else cmd.name_end
        spans.append(
            (cmd.name_end - len(cmd.typed_name), end, f"cat {shlex.quote(str(path))}")
        )
    for start, end, text in sorted(spans, reverse=True):
        command = command[:start] + text + command[end:]
    return command


def _shows_no_content(name: str, flags: list[str]) -> bool:
    """Report grep or rg options that print only file names, counts or nothing."""
    return any(
        flag in _NO_CONTENT_FLAGS
        or (
            flag[:1] == "-"
            and flag[1:2] != "-"
            and _NO_CONTENT_LETTERS[name] & {*flag[1:]}
        )
        for flag in flags
    )


def _credit_write(task_id: str, path: Path) -> None:
    """Count a guarded file the agent just wrote as read in full."""
    if not _is_guarded(path):
        return
    _store.update(task_id, lambda state: state.mark_full(str(path)))


def _resolved(cwd: str, parameters: object) -> Path:
    """Return the absolute path a file tool call names."""
    path = parameters.get("path") if isinstance(parameters, dict) else None
    return (Path(cwd) / os.path.expanduser(str(path or ""))).resolve()


# Update prompts/shared/rules/hooks-llm-prompts.md if this guard's behavior changes.
class FullReadGuard(GatePlugin):
    """Blocks a partial read or shell filter of a skill, rule or workflow file until the agent has read it in full."""

    def on_hook(
        self, hook_name: str, *, logger: logging.Logger, **kwargs: object
    ) -> HookResult | None:
        """Check pi read calls and shell lines that read a guarded file, where the guards are active."""
        if not guards_active():
            return None
        task_id = cast("str", kwargs.get("task_id") or "")
        roots = cast("list[str]", kwargs.get("workspace_roots") or [])
        cwd = roots[0] if roots else os.getcwd()
        if (
            hook_name == PluginScope.TRACK_TOOL_USE
            and kwargs.get("tool_name") == CanonicalTool.WRITE
        ):
            _credit_write(task_id, _resolved(cwd, kwargs.get("parameters")))
            return None
        if hook_name == CanonicalHook.PRE_COMPACT:
            _store.reset(task_id)
            return None
        if hook_name == PluginScope.PRE_SHELL:
            return _check_shell(task_id, cast("str", kwargs.get("command") or ""), cwd)
        if (
            hook_name != CanonicalHook.PRE_TOOL_USE
            or kwargs.get("tool_name") != CanonicalTool.READ
        ):
            return None
        parameters = cast("dict[str, object]", kwargs.get("parameters") or {})
        path = _resolved(cwd, parameters)
        if not _is_guarded(path):
            return None
        start = parameters.get("start_line")
        end = parameters.get("end_line")
        return _check_read(
            task_id,
            path,
            start if isinstance(start, int) else 1,
            end if isinstance(end, int) else None,
        )
