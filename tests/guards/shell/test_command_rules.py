from __future__ import annotations

from contextlib import ExitStack, suppress
import logging
from typing import TYPE_CHECKING

from cline_hooks.core.plugin import collect_contributions, plugins_override
from cline_hooks.core.protocol import set_protocol
from cline_hooks.frontends.antigravity.protocol import AntigravityProtocol
from cline_hooks.frontends.claude_code.protocol import ClaudeCodeProtocol
from cline_hooks.frontends.kiro.protocol import KiroProtocol
from cline_hooks.frontends.opencode.protocol import OpencodeProtocol
from cline_hooks.frontends.pi.protocol import PiProtocol
from cline_hooks.handlers.commands import (
    CommandRule,
    check_rules,
    extract_commands,
    parse_command,
)
from cline_hooks.plugins.build_tools import BuildToolsPlugin
import pytest

from llm_prompts.guards.shell.rules.command_rules import (
    CommandRulesPlugin,
    CommandRulesSpec,
    read_instead,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path

    from cline_hooks.core.plugin import HooksPlugin
    from cline_hooks.core.protocol import Protocol


@pytest.fixture
def use_plugins() -> Iterator[Callable[..., None]]:
    """Restrict plugin loading to the given plugins for the rest of the test.

    Yields:
        A callable taking the plugins to install.
    """
    with ExitStack() as stack:

        def install(*plugins: HooksPlugin) -> None:
            stack.enter_context(plugins_override(plugins))

        yield install


@pytest.fixture
def rules() -> list[CommandRule]:
    """The command rules collected with only CommandRulesPlugin loaded.

    Returns:
        Every rule the plugin contributes, in contribution order.
    """
    return CommandRulesPlugin().all_rules()


class TestCommandRulesPluginCommandRules:
    def test_includes_rm_rule(self, rules: list[CommandRule]) -> None:
        commands = [r.command for r in rules]
        assert "rm" in commands


class TestCommandRulesPluginGitCommitMessageRule:
    def test_single_line_commit_message_is_allowed(
        self, rules: list[CommandRule]
    ) -> None:
        commands = extract_commands(
            parse_command('git commit -m "single line message"')
        )
        assert check_rules(commands, rules) is None

    def test_multi_line_commit_message_is_blocked(
        self, rules: list[CommandRule]
    ) -> None:
        commands = extract_commands(parse_command('git commit -m "line one\nline two"'))
        violated = check_rules(commands, rules)
        assert violated is not None
        assert violated.command == "git"
        assert violated.message.startswith(
            "Commit messages MUST be single-line with no body."
        )


def _violated(rules: list[CommandRule], command: str) -> CommandRule | None:
    return check_rules(extract_commands(parse_command(command)), rules)


class TestCommandRulesPluginCommitMessageContentRule:
    @pytest.mark.parametrize(
        "message",
        [
            "feat: add parser, all tests pass",
            "fix: handle empty input; build passes",
            "fix: retry the call (CI green)",
            "chore: bump deps. Checks passed.",
            "fix: lint is passing",
            "refactor: split parser - everything green",
            "fix: tests have passed",
            "chore: everything is green",
            "fix: the build was green",
            "fix: CI has succeeded",
            "chore: CI was successful",
            "fix: tests currently pass",
            "fix: CI still passes",
            "fix: make the build pass on windows, checks pass",
            "fix: ensure the build works - tests pass",
            "fix: add the retry loop (all existing tests pass)",
        ],
    )
    def test_commit_message_claiming_a_pass_is_blocked(
        self, rules: list[CommandRule], message: str
    ) -> None:
        violated = _violated(rules, f'git commit -m "{message}"')
        assert violated is not None
        assert (
            "MUST NOT claim that the build, tests, checks or CI pass"
            in violated.message
        )

    def test_commit_message_with_an_ai_tell_word_is_blocked(
        self, rules: list[CommandRule]
    ) -> None:
        violated = _violated(rules, 'git commit -m "fix: remove a footgun"')
        assert violated is not None
        assert "AI-tell" in violated.message

    @pytest.mark.parametrize(
        "message",
        [
            "feat: add parser",
            "fix: make the build pass on windows",
            "fix: ensure tests pass on Windows",
            "test: verify the build passes without network",
            "fix: skip the step if checks pass",
            "fix: stop the flaky test failing",
            "docs: explain how CI checks run",
            "fix: ensure the retry loop in the parser still handles every empty input so that all the tests pass",
            "fix: prevent tests passing without assertions",
            "fix: stop the flaky test from passing by accident when the setup is skipped",
            "feat: test pass-through of the config",
            "fix: check that tests pass",
            "fix: confirm the tests pass",
        ],
    )
    def test_commit_message_without_a_pass_claim_is_allowed(
        self, rules: list[CommandRule], message: str
    ) -> None:
        assert _violated(rules, f'git commit -m "{message}"') is None

    @pytest.mark.parametrize(
        "message",
        [
            "test: add test_parses_empty_input",
            "test: rename tests/test_parser.py::test_empty",
            "test: add it('parses empty input')",
            "test: add test.each([1])('accepts input', fn)",
            "test: add describe.each([[1, 2]]) ('accepts input', fn)",
            "test: add it.each\\`a | b\\`('accepts input', fn)",
        ],
    )
    def test_commit_message_listing_a_test_name_is_blocked(
        self, rules: list[CommandRule], message: str
    ) -> None:
        violated = _violated(rules, f'git commit -m "{message}"')
        assert violated is not None
        assert "MUST NOT list test names" in violated.message

    @pytest.mark.parametrize(
        "command",
        [
            "git commit -m ok -m 'tests pass'",
            "git commit --message='tests pass'",
            "git commit --message 'tests pass'",
            "git commit -m'tests pass'",
            "git commit -am 'tests pass'",
            "git -C /repo commit -m 'tests pass'",
            'git add . && git commit -m "$(cat <<EOF\ntests pass\nEOF\n)"',
        ],
    )
    def test_every_form_of_message_flag_is_checked(
        self, rules: list[CommandRule], command: str
    ) -> None:
        assert _violated(rules, command) is not None

    @pytest.mark.parametrize(
        "command",
        [
            "git log -m 'tests pass'",
            "git log --grep commit -m 'tests pass'",
            "git commit --amend --no-edit",
        ],
    )
    def test_other_commands_and_messageless_commits_are_allowed(
        self, rules: list[CommandRule], command: str
    ) -> None:
        assert _violated(rules, command) is None

    @pytest.mark.parametrize(
        "command",
        [
            "git commit -F message.txt",
            "git commit --file message.txt",
            "git commit --file=message.txt",
            "git commit -aF message.txt",
            "git commit -Fmessage.txt",
            "git -C /repo commit -F -",
        ],
    )
    def test_commit_message_read_from_a_file_is_blocked(
        self, rules: list[CommandRule], command: str
    ) -> None:
        violated = _violated(rules, command)
        assert violated is not None
        assert 'git commit -m "<one line>"' in violated.message

    @pytest.mark.parametrize(
        "command",
        ["git log -F pattern", "git commit -m '-Fix the parser'", "git commit -mF"],
    )
    def test_other_uses_of_the_file_flag_letter_are_allowed(
        self, rules: list[CommandRule], command: str
    ) -> None:
        assert _violated(rules, command) is None


class TestCommandRulesPluginInlineJsonRule:
    @pytest.mark.parametrize(
        "command",
        [
            "curl -s https://example.test/api | python3 -c 'import json,sys; print(json.load(sys.stdin)[\"id\"])'",
            "gh api repos/o/r | python -c 'import json,sys; print(json.loads(sys.stdin.read()))'",
            'cat out.json | node -e \'console.log(JSON.parse(require("fs").readFileSync(0, "utf8")).id)\'',
            "node --eval 'JSON.parse(require(\"fs\").readFileSync(0))' < out.json",
            "curl -s x | python3 -c 'import json,sys\ntext = sys.stdin.read().strip()\nprint(json.loads(text))'",
            "curl -s x | python3 -c 'import json,sys\nfor line in sys.stdin:\n    json.loads(line)'",
            'curl -s x | node -e \'JSON.parse(require("fs").readFileSync(process.stdin.fd, "utf8"))\'',
            "curl -s x | python3 -c 'import json,os,sys\njson.load(os.fdopen(sys.stdin.fileno()))'",
            "curl -s x | python3 -c 'import json\nwith open(0) as f:\n    json.load(f)'",
            "curl -s x | python3 -c 'import json,sys\nraw = sys.stdin.read()\nbody = raw.strip()\njson.loads(body)'",
            'curl -s x | node -e \'let d=""; process.stdin.on("data", c => d += c).on("end", () => JSON.parse(d))\'',
            'curl -s x | node -e \'const text = require("fs").readFileSync("/dev/stdin", "utf8"); JSON.parse(text)\'',
            "python3 -c 'import json,sys; json.load(sys.stdin)' < out.json",
            "python3 -c 'import json,sys; json.load(sys.stdin)' <<EOF\n{\"id\": 1}\nEOF\n",
            "/usr/bin/python3 -c 'import json,sys; json.load(sys.stdin)'",
            "curl -s x | python3 -c 'import json\nimport sys\nprint(json.load(sys.stdin))'",
            "gh api repos/o/r | uv run python -c 'import json,sys; print(json.load(sys.stdin))'",
            "curl -s x | uv run --with requests python3 -c 'import json,sys; json.load(sys.stdin)'",
            "curl -s x | uv run --python 3.12 python -c 'import json,sys; json.load(sys.stdin)'",
            "curl -s x | python3 -c 'from json import load\nimport sys\nprint(load(sys.stdin))'",
            "curl -s x | python3 -c 'from json import loads as parse\nimport sys\nparse(sys.stdin.read())'",
            "curl -s x | python3 -c 'import json as j, sys; j.load(sys.stdin)'",
            "curl -s x | python3 -c 'import json\nfrom sys import stdin\njson.load(stdin)'",
            "curl -s x | python3 -c 'import json\ndata = input()\njson.loads(data)'",
            "curl -s x | python3 -c 'import json\njson.load(open(\"/dev/stdin\"))'",
        ],
    )
    def test_inline_script_parsing_json_from_stdin_is_blocked(
        self, rules: list[CommandRule], command: str
    ) -> None:
        violated = _violated(rules, command)
        assert violated is not None
        assert "jq" in violated.message

    @pytest.mark.parametrize(
        "command",
        [
            "curl -s x | uv run script.py",
            "curl -s x | uv run --script parse.py",
            "curl -s x | python3 script.py",
            "curl -s x | uv run python script.py",
            "curl -s x | uv run script.py -c 'json.load(sys.stdin)'",
            "curl -s x | uv run --with requests python -c 'print(1)'",
            "curl -s x | uv run --with python script.py -c 'json.load(sys.stdin)'",
            "curl -s x | python3 -c 'print(\"json.load(sys.stdin)\")'",
            "curl -s x | python3 -c 'from json import dumps\nimport sys\nprint(dumps(sys.stdin.read()))'",
            "curl -s x | python3 -c 'import sys\nfrom foo import load\nprint(load(sys.stdin))'",
            "python3 -c 'import json; print(json.loads(\"{}\"))'",
            "curl -s x | python3 -c 'import json; print(json.loads(\"{}\"))'",
            "python3 -c 'import json; json.load(open(\"a.json\"))' < out.json",
            "curl -s x | python3 -c 'import json,sys\nprint(sys.stdin.read())\nprint(json.loads(\"[1]\"))'",
            "curl -s x | python3 -c 'import json,sys\nprint(json.load(open(\"a.json\")), len(sys.stdin.read()))'",
            "curl -s x | node -e 'JSON.parse(\"{}\")'",
            "node --eval 'JSON.parse(1)' < out.json",
            "curl -s x | node -e 'console.log(JSON.parse(\"{}\"), process.stdin.isTTY)'",
            "curl -s x | node -e 'const data = \"{}\"; console.log(JSON.parse(data), process.stdin.isTTY)'",
            'curl -s x | node -e \'let d = "{}"; process.stdin.on("data", c => c); JSON.parse(d)\'',
            'curl -s x | node -e \'const t = require("fs").readFileSync("a"); process.stdin.resume(); JSON.parse(t)\'',
            "curl -s x | node -e 'console.log(\"JSON.parse(x)\")'",
            'curl -s x | node -e \'const data = process.stdin.isTTY ? "{}" : "[]"; JSON.parse(data)\'',
            'curl -s x | node -e \'const live = process.stdin.readable; JSON.parse(live ? "{}" : "[]")\'',
            'curl -s x | python3 -c \'import json,sys\ndata = "{}" if sys.stdin.isatty() else "[]"\njson.loads(data)\'',
            'curl -s x | python3 -c \'import json\nfrom sys import stdin\njson.loads("{}" if stdin.closed else "[]")\'',
            "curl -s x | python3 script.py -c 'json.load(sys.stdin)'",
            "curl -s x | node script.js -e 'JSON.parse(1)'",
            "curl -s x | python3 -m json.tool",
            "curl -s x | python3 -c 'import sys; print(sys.stdin.read().upper())'",
            "python3 -c 'import json; print(json.dumps({\"a\": 1}))'",
            "python3 -c 'import json; print(json.load(open(\"out.json\")))'",
            "node -e 'console.log(JSON.stringify({a: 1}))'",
            "node script.js < out.json",
            "curl -s x | jq .id",
            "python3 - <<EOF\nimport json,sys\nprint(json.load(sys.stdin))\nEOF\n",
            "tee notes.md <<EOF\npython3 -c 'json.load(sys.stdin)'\nEOF\n",
            "printf %s \"curl x | python3 -c 'json.load(sys.stdin)'\"",
            "git commit -m 'fix: replace python3 -c json.load(sys.stdin) with jq'",
            "rg 'python3 -c .*json.load' docs",
        ],
    )
    def test_scripts_tools_and_snippets_without_piped_json_parsing_are_allowed(
        self, rules: list[CommandRule], command: str
    ) -> None:
        assert _violated(rules, command) is None


class TestBlockMessagesNameAnAlternative:
    @pytest.mark.parametrize(
        ("command", "expected"),
        [
            ("git commit -m 'a\nb'", 'git commit -m "<one line>"'),
            ("git commit -F m.txt", 'git commit -m "<one line>"'),
            ("git commit -m 'fix: all tests pass'", 'git commit -m "<one line>"'),
            ("git commit -m 'fix: test_foo'", 'git commit -m "<one line>"'),
        ],
    )
    def test_message_names_the_frontend_tool_or_command(
        self, use_plugins: Callable[..., None], command: str, expected: str
    ) -> None:
        set_protocol(ClaudeCodeProtocol())
        use_plugins(CommandRulesPlugin(), BuildToolsPlugin())
        rules = [
            *CommandRulesPlugin().all_rules(),
            *(
                rule
                for rules in collect_contributions(CommandRulesSpec.command_rules, list)
                for rule in rules
            ),
        ]
        violated = _violated(rules, command)
        assert violated is not None
        assert expected in violated.message

    @pytest.mark.parametrize(
        ("protocol", "tool_name"),
        [
            (ClaudeCodeProtocol, "Read"),
            (PiProtocol, "read"),
            (AntigravityProtocol, "view_file"),
            (KiroProtocol, "read"),
            (OpencodeProtocol, "read"),
        ],
    )
    def test_read_message_uses_the_native_tool_name(
        self, protocol: type[Protocol], tool_name: str
    ) -> None:
        set_protocol(protocol())
        assert f"the {tool_name} tool" in read_instead()


def _frontend_name() -> str:
    spec = PiProtocol.frontend_spec
    assert spec is not None
    return spec.name


@pytest.mark.parametrize(
    "command",
    [
        "a=(1 2); fuser -k 8080/tcp",
        "for ((i=0;i<3;i++)); do echo; done; fuser -k 8080/tcp",
        "[[ -f x ]] && fuser -k 8080/tcp",
    ],
)
def test_unparsable_lines_still_block_a_rule_step(
    monkeypatch: pytest.MonkeyPatch, command: str
) -> None:
    from llm_prompts.guards.shell_rules import ShellRules

    monkeypatch.setenv("CLINE_HOOKS_FRONTEND", _frontend_name())
    result = ShellRules().on_hook(
        "PreShell", logger=logging.getLogger("t"), command=command, workspace_roots=[]
    )
    assert result is not None
    assert "Blocked step: `fuser" in str(result.block).splitlines()[0]


def test_the_real_pre_shell_handler_keeps_the_step_line(
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    import io
    import json
    from unittest.mock import patch

    from cline_hooks._main import _run_hook

    monkeypatch.setenv("CLINE_HOOKS_FRONTEND", _frontend_name())
    payload = {
        "session_id": "s1",
        "cwd": str(tmp_path),
        "hook_event_name": "tool_call",
        "tool_name": "bash",
        "agent_id": "x",
        "tool_input": {"command": "echo hi && rm -f x", "timeout": 5},
    }
    with (
        plugins_override([CommandRulesPlugin()]),
        patch("sys.stdin", io.StringIO(json.dumps(payload))),
        pytest.raises(SystemExit),
    ):
        _run_hook()
    assert "Blocked step: `rm -f x`. Nothing ran." in capsys.readouterr().err


@pytest.mark.parametrize(
    "case",
    [
        (True, "echo hi", False),
        (True, "true", False),
        (False, "echo hi", True),
        (True, "rm -f x", False),
    ],
)
def test_nested_calls_skip_top_level_only_rules(
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    case: tuple[bool, str, bool],
) -> None:
    import io
    import json
    from unittest.mock import patch

    from cline_hooks._main import _run_hook

    nested, command, blocked = case
    monkeypatch.setenv("CLINE_HOOKS_FRONTEND", _frontend_name())
    payload = {
        "session_id": "s1",
        "cwd": str(tmp_path),
        "hook_event_name": "tool_call",
        "tool_name": "bash",
        "agent_id": "x",
        "tool_input": {"command": command, "timeout": 5},
    }
    if nested:
        payload["parent_tool_call_id"] = "parent1"
    with (
        plugins_override([CommandRulesPlugin()]),
        patch("sys.stdin", io.StringIO(json.dumps(payload))),
        suppress(SystemExit),
    ):
        _run_hook()
    assert ("MUST NOT use standalone" in capsys.readouterr().err) is blocked


def test_blocked_step_shows_newlines() -> None:
    from llm_prompts.guards.shell.nodes import blocked_prefix

    assert "a \\n b" in blocked_prefix("git commit -m 'a\nb'", 1)


class TestCommandRulesPluginSideEffectPipeRule:
    @pytest.mark.parametrize(
        "command",
        [
            "git push --force-with-lease origin x 2>&1 | tail -3",
            "git -C /repo push | head",
            "gh pr create --title x | grep url",
            "gh pr merge 5 | tail",
            "npm publish | tail -5",
            "twine upload dist/* | grep ok",
        ],
    )
    def test_side_effect_command_piped_into_a_filter_is_blocked(
        self, rules: list[CommandRule], command: str
    ) -> None:
        violated = _violated(rules, command)
        assert violated is not None
        assert "mktemp" in violated.message

    @pytest.mark.parametrize(
        "command",
        [
            "git log | head",
            "git push origin x",
            "git push origin x > out.txt",
            "gh pr view 5 | grep title",
            "git push | cat",
        ],
    )
    def test_other_pipes_are_allowed(
        self, rules: list[CommandRule], command: str
    ) -> None:
        assert _violated(rules, command) is None
