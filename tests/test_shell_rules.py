"""Tests for the shell command rules of the guards."""

from __future__ import annotations

import logging
import subprocess
from pathlib import Path

import pytest
from cline_hooks.core.plugin import HookResult
from cline_hooks.handlers.commands import check_rules, extract_commands

from llm_prompts.guards.shell import gh_calls
from llm_prompts.guards.shell.external_repo import external_repo_block
from llm_prompts.guards.shell_rules import _ERREXIT_NOTE, ShellRules

ASK_TOOL = "ask_user"


@pytest.fixture
def guards_on(monkeypatch: pytest.MonkeyPatch) -> None:
    """Turn the guards on."""
    monkeypatch.setenv("CLINE_HOOKS_FRONTEND", "pi")


def corrected(command: str, root: Path | None = None) -> HookResult | None:
    """Return the rules' PreShell result for the shell line, run in `root` where given."""
    return ShellRules().on_hook(
        "PreShell",
        logger=logging.getLogger("test"),
        command=command,
        workspace_roots=[str(root)] if root else [],
    )


@pytest.fixture
def checkouts(tmp_path: Path) -> tuple[Path, Path]:
    """Return a primary checkout and a linked worktree of it, each with a `sub` folder."""
    primary, linked = tmp_path / "primary", tmp_path / "linked"
    (primary / "sub").mkdir(parents=True)
    git = ["git", "-C", str(primary), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run([*git, "init", "-q"], check=True)
    subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "x"], check=True)
    subprocess.run([*git, "worktree", "add", "-q", str(linked)], check=True)
    (linked / "sub").mkdir()
    return primary, linked


def blocks(command: str) -> bool:
    """Report whether the rules block the shell line."""
    import bashlex  # type: ignore[import-untyped]

    commands = extract_commands(bashlex.parse(command))
    return check_rules(commands, ShellRules().command_rules()) is not None


@pytest.mark.usefixtures("guards_on")
class TestShellRules:
    @pytest.mark.parametrize(
        "command",
        [
            "set -o errexit",
            "set -e -o errexit",
            "set -eo errexit",
            "fuser -k 8080/tcp",
            "kill $(lsof -ti:8080)",
            "lsof -ti :8080 | xargs kill",
            "docker compose down -v",
            "docker-compose down --volumes",
            "docker volume rm data",
            "docker volume prune",
        ],
    )
    def test_blocks(self, command: str) -> None:
        assert blocks(command)

    @pytest.mark.parametrize(
        "command",
        [
            "set -e",
            "set -euo pipefail",
            "set -o pipefail",
            "fuser 8080/tcp",
            "lsof -i :8080",
            "kill 123",
            "docker compose down",
            "docker volume ls",
        ],
    )
    def test_allows(self, command: str) -> None:
        assert not blocks(command)

    @pytest.mark.parametrize(
        "command",
        [
            "python3 -c 'import json,sys; print(json.load(sys.stdin))' < x.json",
            "curl -s x | python -c 'import json,sys; print(json.loads(sys.stdin.read()))'",
            "python3.12 -c 'import json; json.load(open(\"x.json\"))'",
            "uv run python -c 'import json; json.load(open(\"x.json\"))'",
            "uv run --frozen python3.12 -c 'import json; json.loads(s)'",
            "node -e 'console.log(JSON.parse(require(\"fs\").readFileSync(0)))' < x.json",
            "node --eval 'JSON.parse(x)'",
            "node -p 'JSON.parse(x).a'",
            "node --print 'JSON.parse(x).a'",
            "uv run --with rich python -c 'import json; json.loads(s)'",
            "uv run -p 3.12 python -c 'import json; json.loads(s)'",
            "uv run --directory x python -c 'import json; json.loads(s)'",
            "python3 -W ignore -c 'import json; json.loads(s)'",
            "node -r x -e 'JSON.parse(s)'",
            "node -pe 'JSON.parse(s).a'",
        ],
    )
    def test_points_inline_json_scripts_to_jq(self, command: str) -> None:
        result = corrected(command)
        assert result is not None
        assert "jq" in str(result.block)

    @pytest.mark.parametrize(
        "command",
        [
            "cat x.json | less",
            "python3 -c 'print(1)' x.json",
            "python3 -c 'print(\"use json.dumps\")'",
            "python3 -c 'import orjson; orjson.loads(s)'",
            "python3 -m json.tool x.json",
            "python3 script.py -c json.load",
            "python3 -W ignore script.py -c json.load",
            "uv run pytest -c json.load",
            "grep 'JSON.parse' file.js",
            "node -e 'console.log(1)'",
            "node app.js -e JSON.parse",
            "fai-prompts benchmark --input x.json | jq .",
        ],
    )
    def test_allows_other_json_commands(self, command: str) -> None:
        assert corrected(command) is None

    @pytest.mark.parametrize(
        ("command", "fixed"),
        [
            ("set -e", "true"),
            ("set -euo pipefail", "set -uo pipefail"),
            ("set -eo pipefail && make", "set -o pipefail && make"),
            ("set -e -o pipefail; make", "set -o pipefail; make"),
            ("cd app && set -e; make", "cd app && true; make"),
            ("set -e # comment", "true # comment"),
            ("set -e >/dev/null", "true >/dev/null"),
            ('set "-e" -o pipefail', "set -o pipefail"),
            ("set -o pipefail -e", "set -o pipefail"),
            ("echo $(set -e)", "echo $(true)"),
            ("set -e\nset -ex", "true\nset -x"),
            ("set -e foo", "set foo"),
            ('set -e -x "$@"', 'set -x "$@"'),
            ('set -e "$@" foo', 'set "$@" foo'),
        ],
    )
    def test_drops_errexit_and_runs(self, command: str, fixed: str) -> None:
        result = corrected(command)
        assert result is not None and result.block is None
        assert result.updated_input == {"command": fixed}
        assert result.notes

    @pytest.mark.parametrize(
        "command", ['set -e "$@"', "set -e $args", "set -e `args`", "set -e *"]
    )
    def test_blocks_a_set_that_may_run_bare(self, command: str) -> None:
        result = corrected(command)
        assert result is not None and result.block and not result.updated_input

    @pytest.mark.parametrize(
        "command",
        [
            "set -uo pipefail",
            "set +e",
            "set -o pipefail foo -e",
            "echo set -e",
            'echo "set -e"',
            "cat <<EOF\nset -e\nEOF",
            "make",
            "git push 2>&1 | tail -2",
        ],
    )
    def test_leaves_other_commands(self, command: str) -> None:
        assert corrected(command) is None

    def test_leaves_commands_when_guards_are_off(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("CLINE_HOOKS_FRONTEND")
        assert corrected("set -e") is None


@pytest.mark.real_io
@pytest.mark.usefixtures("guards_on")
class TestStashInWorktrees:
    @pytest.mark.parametrize(
        "command",
        [
            "git stash -u",
            "cd sub && git stash pop",
        ],
    )
    def test_blocks_stash_in_a_linked_worktree(
        self, checkouts: tuple[Path, Path], command: str
    ) -> None:
        result = corrected(command, checkouts[1])
        assert result is not None and "git diff > " in str(result.block)

    def test_a_block_from_another_check_does_not_name_a_stash_step(
        self, checkouts: tuple[Path, Path]
    ) -> None:
        line = "git stash; python3 filter_findings.py --scope | head -400"
        result = corrected(line, checkouts[1])
        assert result is not None
        block = str(result.block)
        assert "--scope" in block
        assert block.startswith("Blocked. Nothing ran.")
        assert "Blocked step: `git stash`" not in block
        assert block.count("Blocked. ") == 1

    def test_a_block_of_a_chained_call_says_no_step_ran(
        self, checkouts: tuple[Path, Path]
    ) -> None:
        chained = corrected("cd sub && git stash pop", checkouts[1])
        alone = corrected("git stash pop", checkouts[1])
        assert chained is not None
        assert str(chained.block).startswith(
            "Blocked step: `git stash pop`. Nothing ran."
        )
        assert "run them again" in str(chained.block).splitlines()[0]
        assert alone is not None
        assert str(alone.block).startswith(
            "Blocked step: `git stash pop`. Nothing ran."
        )
        assert "run them again" not in str(alone.block).splitlines()[0]

    def test_blocks_stash_run_in_a_linked_worktree_with_dash_c(
        self, checkouts: tuple[Path, Path]
    ) -> None:
        primary, linked = checkouts
        result = corrected(f"git -C {linked} stash pop", primary)
        assert result is not None and result.block

    @pytest.mark.parametrize(
        ("command", "linked"),
        [
            ("git stash list", True),
            ("git stash pop", False),
        ],
    )
    def test_allows_stash_listing_and_the_primary_checkout(
        self, checkouts: tuple[Path, Path], command: str, linked: bool
    ) -> None:
        assert corrected(command, checkouts[linked]) is None


@pytest.mark.usefixtures("guards_on")
def test_rule_block_of_a_chained_call_names_the_step_and_says_nothing_ran() -> None:
    result = corrected("echo hi && fuser -k 8080/tcp; ls")
    assert result is not None
    first_line = str(result.block).splitlines()[0]
    assert first_line.startswith("Blocked step: `fuser -k 8080/tcp`. Nothing ran.")
    assert "kill <pid>" in first_line


@pytest.mark.usefixtures("guards_on")
@pytest.mark.parametrize(
    ("command", "replacement"),
    [
        ("set -o errexit", "|| exit 1"),
        ("fuser -k 8080/tcp", "kill <pid>"),
        ("kill $(lsof -ti:8080)", "kill <pid>"),
        ("lsof -ti :8080 | xargs kill", "lsof -i :<port>"),
        ("docker volume rm data", ASK_TOOL),
        ("docker compose down -v", "DELETE FROM"),
    ],
)
def test_rule_blocks_name_the_replacement(command: str, replacement: str) -> None:
    import bashlex

    commands = extract_commands(bashlex.parse(command))
    assert replacement in str(check_rules(commands, ShellRules().command_rules()))


@pytest.mark.usefixtures("guards_on")
@pytest.mark.parametrize(
    ("command", "replacement"),
    [
        ("python3 -c 'import json; json.loads(s)'", "| jq '.field'"),
        ("set -e $x", "set -u"),
    ],
)
def test_hook_blocks_name_the_replacement(command: str, replacement: str) -> None:
    result = corrected(command)
    assert result is not None and replacement in str(result.block)


def test_errexit_note_names_the_replacement() -> None:
    assert "|| exit 1" in _ERREXIT_NOTE


@pytest.mark.parametrize(
    "command",
    [
        "echo hi > /tmp/out.txt",
        "make 2>&1 | tee /tmp/build.log",
        "cp a /tmp/x",
        "cp a /tmp/x 2>/dev/null",
        "mv a /tmp/x > /dev/null",
        "cp -t /tmp/dest src",
        "mv --target-directory=/tmp/dest src",
    ],
)
@pytest.mark.usefixtures("guards_on")
def test_literal_tmp_write_warns_without_blocking(command: str) -> None:
    result = corrected(command)
    assert result is not None
    assert result.updated_input is None
    assert result.notes
    assert "$TMPDIR" in result.notes[0]


@pytest.mark.parametrize(
    "command",
    ["echo hi > $TMPDIR/out.txt", "cp /tmp/in.txt out"],
)
@pytest.mark.usefixtures("guards_on")
def test_other_writes_get_no_tmp_warning(command: str) -> None:
    assert corrected(command) is None


@pytest.mark.usefixtures("guards_on", "own_repos")
class TestExternalRepoWrites:
    @pytest.fixture
    def own_repos(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(
            "llm_prompts.guards.shell.external_repo.configured_list",
            lambda _name: ["github.com/mine/*"],
        )
        monkeypatch.setattr(
            "llm_prompts.guards.shell.external_repo.configured", lambda _name: True
        )

    def test_allows_a_write_with_no_own_repos(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            "llm_prompts.guards.shell.external_repo.configured_list", lambda _name: []
        )
        assert corrected("gh issue create -R aliou/pi-processes") is None

    @pytest.mark.parametrize(
        "command",
        [
            "gh issue create -R aliou/pi-processes --title x",
            "gh issue create --repo=aliou/pi-processes",
            "cd /x && gh pr comment 3 -R aliou/pi-processes -b hi",
            "gh pr review https://github.com/aliou/pi-processes/pull/3 -a",
            "gh api -X POST repos/aliou/pi-processes/issues -f title=x",
            "gh api repos/aliou/pi-processes/issues -f title=x",
            "gh api --method PATCH /repos/aliou/pi-processes/issues/3",
            "gh issue close 193 -R aliou/pi-processes",
            "gh issue pin 3 -R aliou/pi-processes",
            "gh pr ready 3 -R aliou/pi-processes",
            "gh -R aliou/pi-processes issue create --title x",
            "gh api -X DELETE repos/aliou/pi-processes/issues/3",
            "gh api --method PUT repos/aliou/pi-processes/issues/3/lock",
        ],
    )
    def test_blocks_a_write_outside_own_repos(self, command: str) -> None:
        result = corrected(command)
        assert result and result.block
        assert "aliou/pi-processes" in result.block

    @pytest.mark.parametrize(
        "command",
        [
            "gh issue create -R mine/prompts --title x",
            "gh api -X POST repos/mine/prompts/issues -f title=x",
            "gh issue list -R aliou/pi-processes",
            "gh api repos/aliou/pi-processes/issues",
        ],
    )
    def test_allows_own_repos_reads_and_unaimed_calls(self, command: str) -> None:
        assert corrected(command) is None

    def test_keeps_the_host_of_an_api_path(self) -> None:
        result = corrected(
            "gh api --hostname h.example -X POST repos/mine/prompts/issues"
        )
        assert result and result.block
        assert "h.example/mine/prompts" in result.block

    def test_blocks_an_unresolved_repo_without_origin(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            "llm_prompts.guards.shell.gh_calls.checkout_repo", lambda _cwd: None
        )
        result = corrected("gh issue create --title x")
        assert result and result.block
        assert "unresolved" in result.block

    def test_allows_a_write_with_the_guard_off(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            "llm_prompts.guards.shell.external_repo.configured", lambda _name: False
        )
        assert corrected("gh issue create -R aliou/pi-processes") is None

    @pytest.mark.parametrize(
        "command",
        [
            "gh api graphql -f query='mutation { addComment(input: {}) { id } }'",
            "gh api graphql -F query=@q -f query='mutation M { x }'",
            "gh api --hostname h.example graphql -f query='mutation { x }'",
        ],
    )
    def test_blocks_a_graphql_mutation(self, command: str) -> None:
        result = corrected(command)
        assert result and result.block
        assert "GraphQL" in result.block

    @pytest.mark.parametrize(
        ("repo", "blocked"), [("mine/prompts", False), ("acme/other", True)]
    )
    def test_graphql_mutation_by_node_id_follows_its_repo(
        self, monkeypatch: pytest.MonkeyPatch, repo: str, blocked: bool
    ) -> None:
        monkeypatch.setattr(gh_calls, "node_repo", lambda _id: repo)
        result = corrected(
            "gh api graphql -f query='mutation($i:ID!){setIssueStatus(input:{issueId:$i}){clientMutationId}}' -f i=I_kwDOabcdef12"
        )
        assert bool(result and result.block) is blocked

    @pytest.mark.parametrize(
        ("field", "blocked"),
        [
            ("-fi=I_kwDOzyxwvu98", True),
            ("-Fi=I_kwDOzyxwvu98", True),
            ("--field=i=I_kwDOzyxwvu98", True),
            ("--raw-field=i=I_kwDOzyxwvu98", True),
            ("-fi=I_kwDOabcdef12", False),
        ],
    )
    def test_graphql_mutation_checks_node_ids_in_attached_fields(
        self, monkeypatch: pytest.MonkeyPatch, field: str, blocked: bool
    ) -> None:
        repos = {"I_kwDOabcdef12": "mine/prompts", "I_kwDOzyxwvu98": "acme/other"}
        monkeypatch.setattr(gh_calls, "node_repo", repos.get)
        result = corrected(
            f"gh api graphql -f query='mutation($i:ID!){{closeIssue(input:{{issueId:$i}}){{clientMutationId}}}}' {field}"
        )
        assert bool(result and result.block) is blocked

    def test_blocks_a_graphql_mutation_with_an_inline_foreign_node_id(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        repos = {"I_kwDOabcdef12": "mine/prompts", "I_kwDOzyxwvu98": "acme/other"}
        monkeypatch.setattr(gh_calls, "node_repo", repos.get)
        result = corrected(
            "gh api graphql -f query='mutation($i:ID!){a:setIssueStatus(input:{issueId:$i}){clientMutationId} b:closeIssue(input:{issueId:\"I_kwDOzyxwvu98\"}){clientMutationId}}' -f i=I_kwDOabcdef12"
        )
        assert result and result.block

    @pytest.mark.parametrize(
        ("repos", "blocked"),
        [
            ({"I_kwDOabcdef12": "mine/prompts", "IS_kgACabcdef12": ""}, False),
            ({"I_kwDOabcdef12": "", "IS_kgACabcdef12": ""}, True),
            ({"I_kwDOabcdef12": "mine/prompts"}, True),
        ],
    )
    def test_graphql_mutation_skips_node_ids_without_a_repo(
        self, monkeypatch: pytest.MonkeyPatch, repos: dict[str, str], blocked: bool
    ) -> None:
        monkeypatch.setattr(gh_calls, "node_repo", repos.get)
        result = corrected(
            "gh api graphql -f query='mutation($i:ID!,$s:ID!){setIssueStatus(input:{issueId:$i,statusId:$s}){issue{status{name}}}}' -f i=I_kwDOabcdef12 -f s=IS_kgACabcdef12"
        )
        assert bool(result and result.block) is blocked

    @pytest.mark.parametrize(
        ("command", "blocked"),
        [
            ('I=I_kwDOabcdef12; {gh} -f i="$I"', False),
            ("I='I_kwDOabcdef12' && {gh} -f i=${{I}}", False),
            ('I=$(cat id); {gh} -f i="$I"', True),
            ('{gh} -f i="$I"; I=I_kwDOabcdef12', True),
            ('I=I_kwDOabcdef12 {gh} -f i="$I"', True),
            ("Q='mutation {{ x }}'; gh api graphql -f query=\"$Q\"", True),
        ],
    )
    def test_graphql_mutation_reads_shell_variables(
        self, monkeypatch: pytest.MonkeyPatch, command: str, blocked: bool
    ) -> None:
        monkeypatch.setattr(
            gh_calls, "node_repo", {"I_kwDOabcdef12": "mine/prompts"}.get
        )
        query = "mutation($i:ID!){closeIssue(input:{issueId:$i}){clientMutationId}}"
        result = corrected(command.format(gh=f"gh api graphql -f query='{query}'"))
        assert bool(result and result.block) is blocked

    @pytest.mark.parametrize(
        ("loop", "blocked"),
        [
            ("for id in I_kwDOmine0001 I_kwDOmine0002; do {gh} -f i=$id; done", False),
            (
                'for id in I_kwDOmine0001 I_kwDOmine0002; do {gh} -f i="$id"; done',
                False,
            ),
            ("for id in I_kwDOmine0001 I_kwDOother001; do {gh} -f i=$id; done", True),
            ("for id in I_kwDOmine0001 I_kwDOunknown1; do {gh} -f i=$id; done", True),
            ("for id in I_kwDOmine0001 $(cat ids); do {gh} -f i=$id; done", True),
            ("for id in I_kwDOmine0001; do {gh} -f i=$other; done", True),
        ],
    )
    def test_graphql_mutation_checks_every_for_loop_value(
        self, monkeypatch: pytest.MonkeyPatch, loop: str, blocked: bool
    ) -> None:
        repos = {
            "I_kwDOmine0001": "mine/prompts",
            "I_kwDOmine0002": "mine/prompts",
            "I_kwDOother001": "acme/other",
        }
        monkeypatch.setattr(gh_calls, "node_repo", repos.get)
        query = "mutation($i:ID!){closeIssue(input:{issueId:$i}){clientMutationId}}"
        result = corrected(loop.format(gh=f"gh api graphql -f query='{query}'"))
        assert bool(result and result.block) is blocked

    @pytest.mark.parametrize(
        ("lookup", "block"),
        [
            ("repos/mine/prompts/issues/2899 --jq .node_id", None),
            ("/repos/mine/prompts/pulls/3 -q '.node_id'", None),
            ("repos/acme/other/issues/3 --jq .node_id", "acme/other"),
            ("repos/mine/prompts/issues/3 --jq .title", "resolve"),
        ],
    )
    def test_graphql_mutation_reads_a_node_id_from_a_rest_lookup(
        self, monkeypatch: pytest.MonkeyPatch, lookup: str, block: str | None
    ) -> None:
        monkeypatch.setattr(gh_calls, "node_repo", lambda _id: None)
        query = "mutation($i:ID!){setIssueStatus(input:{issueId:$i}){clientMutationId}}"
        result = corrected(
            f"id=$(gh api {lookup}); gh api graphql -f query='{query}' -f i=$id"
        )
        if block is None:
            assert not (result and result.block)
        else:
            assert result and result.block and block in result.block

    @pytest.mark.parametrize(
        ("repo", "blocked"), [("mine/prompts", False), ("acme/other", True)]
    )
    def test_graphql_mutation_reads_a_lookup_path_with_a_variable(
        self, monkeypatch: pytest.MonkeyPatch, repo: str, blocked: bool
    ) -> None:
        monkeypatch.setattr(gh_calls, "node_repo", lambda _id: None)
        query = "mutation($i:ID!,$s:ID!){setIssueStatus(input:{issueId:$i,statusId:$s}){clientMutationId}}"
        result = corrected(
            f"n=3637; id=$(gh api repos/{repo}/issues/$n --jq .node_id); "
            "s=$(gh api graphql -f query='query{x}' --jq .y); "
            f"gh api graphql -f query='{query}' -f i=$id -f s=$s"
        )
        assert bool(result and result.block) is blocked
        if result and result.block and not blocked:
            raise AssertionError(result.block)

    def test_unresolved_lookup_message_skips_looked_up_variables(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(gh_calls, "node_repo", lambda _id: None)
        result = corrected(
            "n=1; id=$(gh api repos/mine/p/issues/$n --jq .node_id); "
            "gh api graphql -f query='mutation($i:ID!,$r:ID!){a(input:{x:$i,y:$r}){z}}' -f i=$id -f r=I_kwDOabcdef12"
        )
        assert result and result.block
        assert "`I_kwDOabcdef12`" in result.block
        assert "`$id`" not in result.block

    @pytest.mark.parametrize(
        ("node", "blocked"),
        [("I_kwDOabcdef12", False), ("I_kwDOzyxwvu98", True)],
    )
    def test_graphql_mutation_reads_positional_arguments_of_a_function(
        self, monkeypatch: pytest.MonkeyPatch, node: str, blocked: bool
    ) -> None:
        repos = {"I_kwDOabcdef12": "mine/prompts", "I_kwDOzyxwvu98": "acme/other"}
        monkeypatch.setattr(gh_calls, "node_repo", repos.get)
        result = corrected(
            "close() { gh api graphql -f query='mutation($i:ID!){closeIssue(input:{issueId:$i}){clientMutationId}}' "
            f'-f i="$1"; }}; close {node}'
        )
        assert bool(result and result.block) is blocked

    def test_blocks_a_positional_argument_no_call_supplies(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(gh_calls, "node_repo", lambda _id: "mine/prompts")
        result = corrected(
            "gh api graphql -f query='mutation($i:ID!){closeIssue(input:{issueId:$i}){clientMutationId}}' -f i=\"$1\""
        )
        assert result and result.block

    def test_unresolved_graphql_target_names_the_remedy(self) -> None:
        result = corrected(
            "I=$(cat id); gh api graphql -f query='mutation($i:ID!){closeIssue(input:{issueId:$i}){clientMutationId}}' -f i=\"$I\""
        )
        assert result and result.block
        assert "--jq .node_id" in result.block

    def test_unresolved_graphql_target_names_the_value_and_warns_on_variables(
        self,
    ) -> None:
        result = corrected(
            "R=$(cat id); gh api graphql -f query='mutation($r:ID!){addPullRequestReviewThread(input:{pullRequestReviewId:$r}){clientMutationId}}' -f r=$R"
        )
        assert result and result.block
        assert "`$R`" in result.block
        assert "PRRT_" in result.block
        assert "-F owner" in result.block

    @pytest.mark.parametrize(
        ("owner", "blocked"), [("mine/*", False), ("acme/*", True)]
    )
    def test_graphql_mutation_reads_a_node_owned_by_an_account(
        self, monkeypatch: pytest.MonkeyPatch, owner: str, blocked: bool
    ) -> None:
        monkeypatch.setattr(
            subprocess,
            "run",
            lambda *_a, **_k: subprocess.CompletedProcess([], 0, f"{owner}\n"),
        )
        result = corrected(
            "gh api graphql -f query='mutation($i:ID!){updateProjectV2ItemFieldValue(input:{itemId:$i}){clientMutationId}}' -f i=PVTI_lADOabcdef12"
        )
        assert bool(result and result.block) is blocked

    def test_graphql_mutation_reads_a_review_thread_repo(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def gh(args: list[str], **_k: object) -> subprocess.CompletedProcess[str]:
            reads = "...on PullRequestReviewThread{pullRequest{repository{" in args[4]
            maps = ".pullRequest.repository.nameWithOwner" in args[-1]
            out = "mine/prompts" if reads and maps else "PullRequestReviewThread"
            return subprocess.CompletedProcess([], 0, f"{out}\n")

        monkeypatch.setattr(subprocess, "run", gh)
        result = corrected(
            "gh api graphql -f query='mutation($t:ID!){resolveReviewThread(input:{threadId:$t}){thread{id}}}' -f t=PRRT_kwDOabcdef12"
        )
        assert not (result and result.block)

    def test_graphql_mutation_reads_a_project_view_owner(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def gh(args: list[str], **_k: object) -> subprocess.CompletedProcess[str]:
            out = (
                "mine/*"
                if "...on ProjectV2View{project{" in args[4]
                else "ProjectV2View"
            )
            return subprocess.CompletedProcess([], 0, f"{out}\n")

        monkeypatch.setattr(subprocess, "run", gh)
        result = corrected(
            "gh api graphql -f query='mutation($v:ID!){updateProjectV2View(input:{viewId:$v,name:\"x\"}){projectV2View{id}}}' -f v=PVTV_lADOFaWrSc4Bt8Y6zgM-0WA"
        )
        assert not (result and result.block)

    @pytest.mark.parametrize(("login", "blocked"), [("mine", False), ("acme", True)])
    def test_graphql_mutation_reads_an_organization_node_login(
        self, monkeypatch: pytest.MonkeyPatch, login: str, blocked: bool
    ) -> None:
        def gh(args: list[str], **_k: object) -> subprocess.CompletedProcess[str]:
            # Only an Organization fragment on the node resolves the org's login.
            out = f"{login}/*" if "...on Organization{" in args[4] else "Organization"
            return subprocess.CompletedProcess([], 0, f"{out}\n")

        monkeypatch.setattr(subprocess, "run", gh)
        result = corrected(
            "gh api graphql -f owner=O_kgDOabcdef12 -f query='mutation($owner:ID!){createIssueField(input:{ownerId:$owner,name:\"x\",dataType:NUMBER}){clientMutationId}}'"
        )
        assert bool(result and result.block) is blocked

    def test_unresolved_graphql_target_does_not_name_input_when_unused(self) -> None:
        result = corrected(
            "gh api graphql -f query='mutation{createIssueField(input:{ownerId:\"x\"}){clientMutationId}}'"
        )
        assert result and result.block
        assert "--input" not in result.block

    @pytest.mark.parametrize(
        ("stdout", "repo"),
        [("mine/prompts\n", "mine/prompts"), ("PlanningStatus\n", ""), ("", None)],
    )
    def test_node_repo_reads_the_repo_or_a_repo_less_node(
        self, monkeypatch: pytest.MonkeyPatch, stdout: str, repo: str | None
    ) -> None:
        monkeypatch.setattr(
            subprocess,
            "run",
            lambda *_a, **_k: subprocess.CompletedProcess([], 0, stdout),
        )
        assert gh_calls.node_repo("I_kwDOabcdef12") == repo

    def test_node_repo_looks_a_node_up_once(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        calls: list[int] = []

        def run(*_a: object, **_k: object) -> subprocess.CompletedProcess[str]:
            calls.append(1)
            return subprocess.CompletedProcess([], 0, "mine/prompts\n")

        monkeypatch.setattr(subprocess, "run", run)
        assert gh_calls.node_repo("I_kwDOabcdef12") == "mine/prompts"
        assert gh_calls.node_repo("I_kwDOabcdef12") == "mine/prompts"
        assert len(calls) == 1

    def test_graphql_mutation_survives_one_failed_node_lookup(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        calls: list[int] = []

        def run(*_a: object, **_k: object) -> subprocess.CompletedProcess[str]:
            calls.append(1)
            if len(calls) == 1:
                raise subprocess.TimeoutExpired("gh", 10)
            return subprocess.CompletedProcess([], 0, "mine/prompts\n")

        monkeypatch.setattr(subprocess, "run", run)
        assert (
            external_repo_block(
                "gh api graphql -f query='mutation($id:ID!){resolveReviewThread(input:{threadId:$id}){thread{id}}}' -f id=PRRT_kwDOabcdef12"
            )
            is None
        )

    @pytest.mark.parametrize(
        "extra",
        [
            "-F body=@mutation.graphql",
            "-Fbody=@mutation.graphql",
            "--field=body=@mutation.graphql",
            "--input body.json",
            "--input=body.json",
        ],
    )
    def test_blocks_a_graphql_mutation_with_a_field_from_a_file(
        self, monkeypatch: pytest.MonkeyPatch, extra: str
    ) -> None:
        monkeypatch.setattr(gh_calls, "node_repo", lambda _id: "mine/prompts")
        result = corrected(
            f"gh api graphql -f query='mutation($i:ID!){{closeIssue(input:{{issueId:$i}}){{clientMutationId}}}}' -f i=I_kwDOabcdef12 {extra}"
        )
        assert result and result.block

    def test_allows_a_graphql_query(self) -> None:
        assert corrected("gh api graphql -f query='query { viewer { login } }'") is None

    @pytest.fixture
    def remotes(self, tmp_path: Path) -> tuple[Path, Path, Path]:
        """Return checkouts whose origin is an own repo, a foreign repo and unset."""
        git = ["git"]
        made = []
        for name, url in (
            ("mine", "git@github.com:mine/prompts.git"),
            ("theirs", "https://github.com/aliou/pi-processes.git"),
            ("bare", None),
        ):
            path = tmp_path / name
            subprocess.run([*git, "init", "-q", str(path)], check=True)
            if url:
                subprocess.run(
                    [*git, "-C", str(path), "remote", "add", "origin", url],
                    check=True,
                )
            made.append(path)
        return made[0], made[1], made[2]

    @pytest.mark.real_io
    @pytest.mark.usefixtures("own_repos")
    def test_resolves_an_unaimed_write_from_the_checkout(
        self, remotes: tuple[Path, Path, Path]
    ) -> None:
        mine, theirs, _bare = remotes
        assert corrected("gh pr create --fill", mine) is None
        result = corrected("gh pr create --fill", theirs)
        assert result and result.block
        assert "aliou/pi-processes" in result.block

    @pytest.mark.real_io
    @pytest.mark.usefixtures("own_repos")
    def test_resolves_from_a_preceding_cd(
        self, remotes: tuple[Path, Path, Path]
    ) -> None:
        mine, theirs, _bare = remotes
        result = corrected(f"cd {theirs} && gh issue create", mine)
        assert result and result.block
        assert corrected(f"cd {mine} && gh issue create", theirs) is None

    @pytest.mark.real_io
    @pytest.mark.usefixtures("own_repos")
    def test_blocks_an_unaimed_write_with_no_resolvable_repo(
        self, remotes: tuple[Path, Path, Path]
    ) -> None:
        result = corrected("gh issue comment 3 -b hi", remotes[2])
        assert result and result.block


@pytest.mark.usefixtures("guards_on")
@pytest.mark.parametrize(
    ("command", "blocked"),
    [
        (
            "S=~/s/pr-review/filter_findings.py; uv run --script $S --scope >/dev/null; echo '[]' | uv run --script $S",
            True,
        ),
        (
            "python3 filter_findings.py --scope && python3 filter_findings.py <<< '[]'",
            True,
        ),
        ("python3 filter_findings.py --scope | head -400", True),
        ("python3 filter_findings.py --scope 2>&1 | tail -30", True),
        ("python3 filter_findings.py --scope > scope.txt", True),
        ("python3 filter_findings.py --scope", False),
        ("python3 filter_findings.py --scope 2>&1", False),
        ("echo '[]' | python3 filter_findings.py", False),
    ],
)
def test_blocks_hidden_scope_output(command: str, *, blocked: bool) -> None:
    result = corrected(command)
    assert bool(result and result.block) is blocked


@pytest.mark.usefixtures("guards_on")
@pytest.mark.parametrize(
    ("command", "bare", "follow_up"),
    [
        (
            "python3 /s/filter_findings.py --scope --commit abc123 | head -400",
            "python3 /s/filter_findings.py --scope --commit abc123",
            "python3 /s/filter_findings.py --commit abc123",
        ),
        (
            "S=~/s/pr-review/filter_findings.py; uv run --script $S --scope >/dev/null; echo hi",
            "uv run --script ~/s/pr-review/filter_findings.py --scope",
            "uv run --script ~/s/pr-review/filter_findings.py",
        ),
        (
            "uv run --script /s/filter_findings.py --scope --commit=$(git rev-parse HEAD) | cat",
            "uv run --script /s/filter_findings.py --scope --commit <commit>",
            "uv run --script /s/filter_findings.py --commit <commit>",
        ),
        (
            "python3 /s/filter_findings.py --scope --commit HEAD~1 | head",
            "python3 /s/filter_findings.py --scope --commit HEAD~1",
            "python3 /s/filter_findings.py --commit HEAD~1",
        ),
        (
            "/s/filter_findings.py --scope | head",
            "python3 /s/filter_findings.py --scope",
            "python3 /s/filter_findings.py",
        ),
        (
            "/usr/bin/python3 /s/filter_findings.py --scope | head",
            "/usr/bin/python3 /s/filter_findings.py --scope",
            "/usr/bin/python3 /s/filter_findings.py",
        ),
        (
            "uv run /s/filter_findings.py --scope | head",
            "uv run /s/filter_findings.py --scope",
            "uv run /s/filter_findings.py",
        ),
        (
            "python3 '/my dir/filter_findings.py' --scope | head",
            "python3 '/my dir/filter_findings.py' --scope",
            "python3 '/my dir/filter_findings.py'",
        ),
    ],
)
def test_scope_block_names_the_bare_command_and_follow_up(
    command: str, bare: str, follow_up: str
) -> None:
    result = corrected(command)
    assert result is not None
    block = str(result.block)
    assert f"Run this alone: `{bare}`." in block
    assert f"run `<findings JSON or []> | {follow_up}`." in block
    assert (
        block.count("review its whole output") + block.count("Review its whole output")
        == 1
    )


@pytest.mark.usefixtures("guards_on")
@pytest.mark.parametrize(
    "command",
    [
        "x=$((1+2)); fuser -k 8080/tcp",
        "time fuser -k 8080/tcp",
        "cat <<'EOF'\n$(date)\nEOF\nfuser -k 8080/tcp",
    ],
)
def test_rule_block_holds_on_lines_bashlex_cannot_parse(command: str) -> None:
    result = corrected(command)
    assert result is not None
    assert str(result.block).startswith(
        "Blocked step: `fuser -k 8080/tcp`. Nothing ran."
    )


@pytest.mark.usefixtures("guards_on")
@pytest.mark.parametrize(
    ("command", "step"),
    [
        ("echo a | fuser -k 8080/tcp", "fuser -k 8080/tcp"),
        ("(cd x && fuser -k 8080/tcp)", "fuser -k 8080/tcp"),
        (
            "echo a\nfuser -k 8080/tcp 2>/dev/null\necho b",
            "fuser -k 8080/tcp 2>/dev/null",
        ),
        ("echo a && fuser -k '80 80/tcp'", "fuser -k '80 80/tcp'"),
    ],
)
def test_rule_block_names_the_step_as_typed(command: str, step: str) -> None:
    result = corrected(command)
    assert result is not None
    assert str(result.block).startswith(f"Blocked step: `{step}`. Nothing ran.")


@pytest.mark.usefixtures("guards_on")
@pytest.mark.parametrize(
    ("command", "step"),
    [
        (
            "echo hi && python3 -c 'import json; json.loads(s)'; ls",
            "python3 -c 'import json; json.loads(s)'",
        ),
        (
            "echo hi; python3 -c 'import json; json.loads(s)'",
            "python3 -c 'import json; json.loads(s)'",
        ),
        (
            "python3 -c 'import json; json.loads(s)'",
            "python3 -c 'import json; json.loads(s)'",
        ),
    ],
)
def test_other_guards_name_the_step_in_the_first_line(command: str, step: str) -> None:
    result = corrected(command)
    assert result is not None
    first = str(result.block).splitlines()[0]
    assert first.startswith(f"Blocked step: `{step}`. Nothing ran.")


@pytest.mark.usefixtures("guards_on")
def test_a_rewrite_gets_no_nothing_ran_note() -> None:
    result = corrected("echo hi && set -e; ls")
    assert result is not None and result.updated_input is not None
    assert "Nothing ran" not in str(result.block or "")


@pytest.mark.usefixtures("guards_on")
def test_a_first_step_block_does_not_claim_an_earlier_step() -> None:
    from llm_prompts.guards.shell.rules.command_rules import CommandRulesPlugin

    result = CommandRulesPlugin().on_hook(
        "PreShell", logger=logging.getLogger("t"), command="rm -f x; echo hi"
    )
    assert result is not None
    assert "earlier" not in str(result.block).splitlines()[0]


@pytest.mark.usefixtures("guards_on")
def test_inline_json_block_text_is_the_same_from_both_guards() -> None:
    from llm_prompts.guards.shell.rules.command_rules import CommandRulesPlugin

    command = "echo '{}' | python3 -c 'import json,sys; json.load(sys.stdin)'"
    log = logging.getLogger("t")
    rules = CommandRulesPlugin().on_hook("PreShell", logger=log, command=command)
    shell = ShellRules().on_hook("PreShell", logger=log, command=command)
    assert rules is not None and shell is not None
    assert (
        str(rules.block).split("Nothing ran.")[-1]
        == str(shell.block).split("Nothing ran.")[-1]
    )
    assert "MUST parse JSON in the shell with jq" in str(shell.block)


@pytest.mark.usefixtures("guards_on")
def test_command_rules_plugin_names_the_step() -> None:
    from llm_prompts.guards.shell.rules.command_rules import CommandRulesPlugin

    result = CommandRulesPlugin().on_hook(
        "PreShell", logger=logging.getLogger("t"), command="echo hi && rm -f x"
    )
    assert result is not None
    assert str(result.block).startswith("Blocked step: `rm -f x`. Nothing ran.")
