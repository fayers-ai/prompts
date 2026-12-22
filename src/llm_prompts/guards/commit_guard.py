"""Cline-hooks plugin that blocks a submission command, such as git push, until the tests passed on the same files."""

from __future__ import annotations

import json
import os
import re
import shlex
from functools import partial
from typing import TYPE_CHECKING, cast

from cline_hooks.core.plugin import HookResult
from cline_hooks.core.vocabulary import CanonicalHook, CanonicalTool, PluginScope
from cline_hooks.handlers.commands import (
    ParsedCommand,
    is_read_only_git,
)
from cline_hooks.handlers.search_scope import effective_cwd

from .gate import GatePlugin, guards_active
from .git_directory import (
    IN_PROGRESS,
    git_directory,
    subcommand_at,
)
from .pr.draft import ready_block
from .push import leak_names, publish
from .push.submission import submission
from .push.review_block import review_block
from .receipts import (
    ReceiptStore,
    gate_label,
    push_order,
    pushed_refs,
    tree_fingerprint,
)
from .shell.nodes import HEREDOC_BODY

if TYPE_CHECKING:
    import logging


from .commit.base import _parse, _repo, _root
from .pr.create import opens_pr
from .commit.decide import _READ_ONLY_AFTER_TEST, _UNCHAINED, _decided
from .commit.gate_run import (  # ruff: ignore[unused-import]
    _detected_gate,
    _gate_run,
    _run_fingerprint,
    _run_key,
    _step,
    _test_gate,
)
from .commit.pushing import (
    _push_block,
    _push_refspecs,
    _sends_commits,
    _push_remote,
    _push_target,
    _quality_block,
    _unreviewed,
)
from .commit.gates.run import _TestRun
from .commit.staging import (
    _added_earlier,
    _left_out,
    _named,
    _removed_earlier,
    _stage,
    _staged_by_commit,
)
from .commit.gates.uncounted import BEFORE_RUN, note_run, note_uncounted, uncounted_text
from .commit.worktree import (  # ruff: ignore[unused-import]
    _MARKS_CHARS,
    _add_mark,
    _change_paths,
    _dirty,
    _drop_mark,
    _git_diff,
    _unstaged,
)

__all__ = [
    "_MARKS_CHARS",
    "CommitGuard",
    "_TestRun",
    "_add_mark",
    "_detected_gate",
    "_parse",
    "_test_gate",
]

_SKIPPED_RUN = (
    "echo 'Skipped: the tests already passed on these exact files and tool versions.'"
)


_UNSAFE_CD = re.compile(r"^-|[$`~*?\[\]{}\\]")
_REDIRECT_TAIL = re.compile(r"\s(>>?\s*([\w./+-]+))(?:\s+2>&1)?\s*$")


_UNPARSED_RUN = "\0unparsed"


_UNPARSED_NOTE = "The test run was not counted: the shell line did not parse (for example, an unclosed parenthesis). Run the test command alone."


_UNSTAGED_FIXES = "\0unstaged fixes"


_START_UNSEEN = "\0start unseen"


def _git_verb(cmd: ParsedCommand) -> str | None:
    """Return `commit` or `push` where the command is a git commit or push, else None."""
    if cmd.name != "git" or is_read_only_git(cmd):
        return None
    subcommand = cmd.words[subcommand_at(cmd.words) :][:1]
    return subcommand[0] if subcommand in (["commit"], ["push"]) else None


class CommitGuard(GatePlugin):
    """Records passing test runs and blocks a commit or push without one on the current files."""

    def on_hook(
        self, hook_name: str, *, logger: logging.Logger, **kwargs: object
    ) -> HookResult | None:
        """Dispatch a shell event to the receipt recording or the commit check."""
        if not guards_active():
            return None
        if hook_name == PluginScope.PRE_SHELL:
            command = cast("str", kwargs.get("command") or "")
            roots = cast("list[str]", kwargs.get("workspace_roots") or [])
            self._mark(command, roots)
            session = str(kwargs.get("task_id") or "").partition(":")[0]
            return self._skip(command, roots) or self._check(command, roots, session)
        if (
            hook_name == CanonicalHook.POST_TOOL_USE
            and kwargs.get("tool_name") == CanonicalTool.SHELL
        ):
            parameters = cast("dict[str, str]", kwargs.get("parameters") or {})
            roots = cast("list[str]", kwargs.get("workspace_roots") or [])
            result = (
                self._record(
                    parameters, roots, cast("str | None", kwargs.get("tool_result"))
                )
                if kwargs.get("success")
                else None
            )
            if "action" not in parameters:
                self._unmark(parameters.get("command", ""), roots)
            return result
        return None

    def _record(
        self,
        parameters: dict[str, str],
        workspace_roots: list[str],
        tool_result: str | None,
    ) -> HookResult | None:
        """Store a receipt where a passing call's result shows the repo's test command passed as a step that decides the call. The start of the run must have been seen. The files it left changed but unstaged are stored, so a commit waits until they are staged."""
        line = parameters.get("command", "")
        if "action" in parameters:
            return None
        commands = _parse(line)
        if commands is None:
            return self._unparsed(line, workspace_roots)
        for index in _decided(commands, line, tool_result, started=False):
            run = _gate_run(
                commands,
                index,
                workspace_roots,
                line,
                (tool_result,),
            )
            if run:
                toplevel, directory, words = run
                receipts, key = ReceiptStore(), _run_key(*run)
                marks = receipts.update(
                    toplevel,
                    BEFORE_RUN,
                    partial(_drop_mark, key),
                )
                started = json.loads(marks or "{}").get(key)
                if started is None:
                    receipts.record(toplevel, tree_fingerprint(toplevel), _START_UNSEEN)
                    return None
                after = _unstaged(toplevel)
                changed = {
                    name
                    for name in started.keys() | after.keys()
                    if started.get(name) != after.get(name)
                }
                if changed:
                    receipts.update(
                        toplevel,
                        _UNSTAGED_FIXES,
                        partial(_change_paths, changed, set()),
                    )
                receipts.record(toplevel, tree_fingerprint(toplevel))
                receipts.record(
                    toplevel,
                    _run_fingerprint(toplevel),
                    _run_key(toplevel, directory, words),
                )
                return None
        repo = _repo(_root(workspace_roots))
        gate = repo and _test_gate(repo[0])
        if repo and gate and gate.command:
            note_uncounted(repo[0], line, gate.command, _UNCHAINED)
        return None

    def _unmark(self, command: str, workspace_roots: list[str]) -> None:
        """Drop the start marks of the steps of a shell line that finished without counting."""
        commands = _parse(command, split=True) or []
        for index in _decided(commands, command, None, started=True):
            step = _step(commands, index, workspace_roots)
            if step:
                ReceiptStore().update(
                    step[0], BEFORE_RUN, partial(_drop_mark, _run_key(*step))
                )
                note_run(step[0], _run_key(*step), started=False)

    def _mark(self, command: str, workspace_roots: list[str]) -> None:
        """Store the repo's unstaged changes at the start of each step that may decide the shell line, keeping the latest marks per repo, so the record of a test run finds the files it changed."""
        commands = _parse(command, split=True) or []
        for index in _decided(commands, command, None, started=True):
            step = commands[index].name not in _READ_ONLY_AFTER_TEST and _step(
                commands, index, workspace_roots
            )
            if step:
                ReceiptStore().update(
                    step[0],
                    BEFORE_RUN,
                    partial(_add_mark, _run_key(*step), _unstaged(step[0])),
                )
                note_run(step[0], _run_key(*step), started=True)

    def _unparsed(self, line: str, workspace_roots: list[str]) -> HookResult | None:
        """Mark the repo's current files and return a note where an unparsed line names the repo's test command."""
        repo = _repo(_root(workspace_roots))
        gate = repo and _test_gate(repo[0])
        if not repo or not gate or not gate.command:
            return None
        named = r"\s+".join(map(re.escape, gate.command))
        if not re.search(
            rf"(?<![\w-]){named}(?![\w-])", HEREDOC_BODY.sub(r"\g<op>\g<rest>", line)
        ):
            return None
        ReceiptStore().record(repo[0], tree_fingerprint(repo[0]), _UNPARSED_RUN)
        return HookResult(notes=[_UNPARSED_NOTE])

    def _skip(self, command: str, workspace_roots: list[str]) -> HookResult | None:
        """Return a replacement command that skips a test run by itself where the same command last passed on the same files and tool versions."""
        commands = _parse(command)
        if commands and _UNCHAINED.search(command):
            return self._skip_wrapped(command, commands, workspace_roots)
        if not commands:
            return None
        index, head = len(commands) - 1, ""
        if index:
            cd = commands[0]
            if (
                cd.name != "cd"
                or len(cd.words) != 1
                or _UNSAFE_CD.search(cd.words[0])
                or command.count("&&") != 1
            ):
                return None
            head = command.split("&&", 1)[0].rstrip() + " && "
        run = _gate_run(commands, index, workspace_roots, command)
        redirects = commands[index].redirect_outputs
        found = _REDIRECT_TAIL.search(command)
        if (
            not run
            or bool(redirects) != bool(found)
            or (found and shlex.split(found[2]) != redirects)
            or not ReceiptStore().fresh(
                run[0], _run_fingerprint(run[0]), _run_key(*run)
            )
        ):
            return None
        tail = command[found.start() :].rstrip() if found else ""
        return HookResult(
            updated_input={"command": head + _SKIPPED_RUN + tail},
            fallback_notes=[
                "MUST NOT run the tests again: they already passed on these exact files and tool versions."
            ],
        )

    def _skip_wrapped(
        self, command: str, commands: list[ParsedCommand], workspace_roots: list[str]
    ) -> HookResult | None:
        """Return the command with only its deciding test run replaced by a skip, keeping the read-only steps and the redirect around it."""
        for index in _decided(commands, command, None, started=True):
            run = _gate_run(commands, index, workspace_roots, command)
            if (
                run
                and all(
                    cmd.name in {"mktemp", *_READ_ONLY_AFTER_TEST}
                    for cmd in commands[:index]
                )
                and ReceiptStore().fresh(
                    run[0], _run_fingerprint(run[0]), _run_key(*run)
                )
            ):
                cmd = commands[index]
                start = cmd.name_end - len(cmd.typed_name or cmd.name)
                end = cmd.word_ends[-1] if cmd.word_ends else cmd.name_end
                return HookResult(
                    updated_input={
                        "command": command[:start] + _SKIPPED_RUN + command[end:]
                    },
                    fallback_notes=[
                        "MUST NOT run the tests again: they already passed on these exact files and tool versions."
                    ],
                )
        return None

    def _check(
        self, command: str, workspace_roots: list[str], session: str = ""
    ) -> HookResult | None:
        """Return a block for a gh call sending a listed name, or a git commit or submission command in a repo whose tests have not passed on its current files."""
        commands, root = _parse(command, split=True), _root(workspace_roots)
        for index, cmd in enumerate(commands or []):
            if named := publish.publish_block(command, commands or [], index, root):
                return HookResult(block=named)
            if commands and opens_pr(cmd):
                repo = _repo(effective_cwd(commands, index, root))
                if block := ready_block(cmd.words[2:], repo and repo[0]) or (
                    repo
                    and _unreviewed(repo[0], ["HEAD"], session)
                    and review_block(
                        "gh pr create", gate_label(repo[0]), repo[0], session=session
                    )
                ):
                    return HookResult(block=block)
            verb, submits = _git_verb(cmd), submission(cmd)
            if (verb is None and not submits) or commands is None:
                continue
            directory = git_directory(commands, index, workspace_roots)
            repo = _repo(directory)
            if not repo:
                continue
            in_progress = any((repo[1] / marker).exists() for marker in IN_PROGRESS)
            if verb == "push" and (
                pushed := _push_block(repo, cmd.words, command)
                or leak_names.leak_block(repo[0], cmd.words, _push_remote(repo[0]))
            ):
                return HookResult(block=pushed)
            if verb == "push" and (
                sources := _unreviewed(
                    repo[0], _push_refspecs(repo[0], cmd.words)[1], session
                )
            ):
                return HookResult(
                    block=review_block(
                        "git push", gate_label(repo[0]), repo[0], sources, session
                    )
                )
            if (
                verb == "push"
                and _sends_commits(repo[0], cmd.words)
                and (quality := _quality_block(repo[0]))
            ):
                return HookResult(block=quality)
            gate = _test_gate(
                repo[0],
                _removed_earlier(command, commands, index, workspace_roots, repo[0])
                if verb == "commit"
                else set(),
                (
                    refs := pushed_refs(
                        repo[0],
                        {
                            t[0]
                            for spec in _push_refspecs(repo[0], cmd.words)[1]
                            if (t := _push_target(repo[0], spec))
                        },
                    )
                    if verb == "push"
                    else [None]
                )[0],
            )
            if not gate or in_progress:
                continue
            if submits and _dirty(repo[0]):
                return HookResult(
                    block=f"MUST commit or stash all changes before {submits}."
                )
            if gate.error:
                return HookResult(block=gate.error)
            receipts, fingerprints = (
                ReceiptStore(),
                [tree_fingerprint(repo[0], ref=r) for r in refs],
            )
            fixes = json.loads(receipts.stored(repo[0], _UNSTAGED_FIXES) or "[]")
            if fixes:
                words = cmd.words[subcommand_at(cmd.words) + 1 :]
                unadded = (
                    set(fixes)
                    - _added_earlier(command, commands, index, workspace_roots, repo[0])
                    - (
                        _staged_by_commit(directory, words)
                        if verb == "commit"
                        else set()
                    )
                )
                pathspecs = [f":(literal){name}" for name in sorted(unadded)]
                if pathspecs:
                    diff = _git_diff(repo[0], "--name-only", "-z", "--", *pathspecs)
                    unstaged = (
                        unadded
                        if diff.returncode
                        else {n for n in os.fsdecode(diff.stdout).split("\0") if n}
                    )
                    if unstaged and not _stage(repo[0], unstaged):
                        return HookResult(
                            block=f"MUST stage the fixes the test run made to {_named(unstaged)} before {submits or 'git commit'}."
                        )
                left_out = verb == "commit" and _left_out(directory, words, set(fixes))
                if left_out:
                    return HookResult(
                        block=f"MUST commit the fixes the test run made to {_named(left_out)}: the pathspecs of the git commit leave them out."
                    )
                receipts.update(
                    repo[0],
                    _UNSTAGED_FIXES,
                    partial(_change_paths, set(), unadded),
                )
            if submits and not receipts.fresh_all(repo[0], fingerprints):
                unparsed = (
                    " A test run on these files was not counted: its shell line did not parse."
                    if receipts.fresh_all(repo[0], fingerprints, _UNPARSED_RUN)
                    else " A test run on these files was not counted: the guard did not see it start. Run the tests again."
                    if receipts.fresh_all(repo[0], fingerprints, _START_UNSEEN)
                    else ""
                )
                unparsed = unparsed or uncounted_text(
                    receipts, repo[0], fingerprints, gate.command
                )
                return HookResult(
                    block=f"Blocked `{shlex.join([cmd.name, *cmd.words])}`: MUST run the tests with {gate.label}{gate.scope} and see them pass on the current files before {submits}. Run it alone in its own shell call, then run {submits} in a later call. A run counts with a prefix such as `cd <dir> &&` or `timeout`, or redirected to a file. A run that is not the exact command must show its passing output in the tool result or in a file with a literal path, as a path with a shell variable set in the same command, such as `$log`, is not read. A prefix of `env` with only `-i`, `-u <name>` or `<name>=<value>` counts too. It also counts redirected and followed by an `echo` of its exit status, such as `; echo rc=$?` or `; rc=$?; echo rc=$rc`, after any `cd`, `rm`, `mkdir`, `touch` or `<name>=$(mktemp)` steps joined by `&&` and with any later steps, where the tool result shows the echoed line with status 0, such as `rc=0`, or followed by `&& echo`, `printf`, `true`, `pwd`, `ls` or `cat` writing to no file except /dev/null. Later steps after the echo count only when nothing but `&&`-joined `cd`, `rm`, `mkdir` or `touch` steps come before the run, and the run sends both stdout and stderr to a file. It doesn't count when piped or followed by anything else.{unparsed} {push_order(gate.label)}"
                )
        return None
