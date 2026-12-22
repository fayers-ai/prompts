from __future__ import annotations

from contextlib import ExitStack
import time
from typing import TYPE_CHECKING

from cline_hooks.core.frontend import FRONTEND_ENV_KEY
from cline_hooks.core.plugin import (
    HooksPlugin,
    collect_hook_results,
    load_plugins,
    plugins_override,
)
from cline_hooks.core.protocol import get_protocol, set_protocol
from cline_hooks.frontends.kiro.protocol import KiroProtocol
from cline_hooks.frontends.pi.protocol import PiProtocol
from cline_hooks.state.files.tool_usage import top_tools
from fai_core.definitions.ai.frontends.kiro import Kiro
from fai_core.definitions.ai.frontends.pi import Pi
import pytest

from llm_prompts.guards.session.startup_blocks import StartupBlocksPlugin, block_header
from llm_prompts.guards.tools.tool_usage import (
    TOP_TOOLS,
    ToolUsagePlugin,
    _tool_hint,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator


@pytest.fixture
def use_plugins() -> Iterator[Callable[..., None]]:
    with ExitStack() as stack:

        def install(*plugins: HooksPlugin) -> None:
            stack.enter_context(plugins_override(plugins))

        yield install


@pytest.fixture
def pi_frontend(
    use_plugins: Callable[..., None], monkeypatch: pytest.MonkeyPatch
) -> None:
    use_plugins(StartupBlocksPlugin(), ToolUsagePlugin())
    monkeypatch.setenv(FRONTEND_ENV_KEY, Pi.name)
    set_protocol(PiProtocol())


_PI_NAME = Pi.name


def use(task_id: str, server: str, tool: str, **kwargs: object) -> None:
    collect_hook_results(
        load_plugins(),
        "TrackToolUse",
        task_id=task_id,
        tool_name="use_mcp_tool",
        parameters={"server_name": server, "tool_name": tool, "arguments": {}},
        mcp_tool_name=tool,
        **kwargs,
    )


def start(task_id: str = "next", source: str = "startup") -> list[str]:
    return collect_hook_results(
        load_plugins(),
        "TaskStart",
        task_id=task_id,
        workspace_roots=["/ws"],
        source=source,
    ).notes


def injected() -> str:
    [note] = start()
    assert note.startswith(block_header("MCP tools this user often calls"))
    return note.split("\n\n", 1)[1]


def note_for(*names: str) -> str:
    hint = _tool_hint(Pi)
    assert hint is not None
    return hint(names)


@pytest.mark.usefixtures("pi_frontend")
class TestStartupBlock:
    def test_a_later_session_is_told_the_read_tools_used_before(
        self,
    ) -> None:
        assert start() == []
        collect_hook_results(
            load_plugins(),
            "TrackToolUse",
            task_id="s0",
            tool_name="read",
            parameters={"path": "a"},
            mcp_tool_name=None,
        )
        reads = ("read_graph", "IssueGetItem")
        writes = (
            "create_entities",
            "set_metadata",
            "IssueUpdateItem",
            "PullAddComment",
            "IssueWriteActions",
            "send",
        )
        for tool in reads + writes:
            use(f"s-{tool}", "srv", tool)
        use("s1", "send_mail", "read_inbox")

        assert injected() == note_for(
            "mcp__send_mail__read_inbox",
            "mcp__srv__IssueGetItem",
            "mcp__srv__read_graph",
        )

    def test_names_are_sorted_and_only_the_highest_scoring_are_listed(self) -> None:
        names = [f"tool_{index:02d}" for index in range(TOP_TOOLS + 1)]
        for name in reversed(names):
            use(f"first-{name}", "srv", name)
        for name in names[1:]:
            use(f"second-{name}", "srv", name)

        assert injected() == note_for(*(f"mcp__srv__{name}" for name in names[1:]))

    def test_a_tight_budget_drops_the_lowest_scoring_names_before_the_block(
        self,
    ) -> None:
        use("s1", "srv", "aaa")
        use("s2", "srv", "aaa")
        use("s3", "srv", "bbb")
        [block] = ToolUsagePlugin().startup_blocks(["/ws"])

        assert block.body(len(note_for("mcp__srv__aaa"))) == note_for("mcp__srv__aaa")

    def test_each_session_counts_a_tool_once_until_it_restarts(self) -> None:
        for _ in range(3):
            use("s1", "srv", "once")
        start("s1", source="resume")
        use("s1", "srv", "once")
        use("s2", "srv", "twice")
        start("s2")
        use("s2", "srv", "twice")
        use("s3", "srv", "thrice")
        use("s4:agent", "srv", "thrice", agent_id="agent")
        use("s5", "srv", "thrice")

        assert top_tools(_PI_NAME, 5, time.time()) == [
            "mcp__srv__thrice",
            "mcp__srv__twice",
            "mcp__srv__once",
        ]


def test_a_frontend_without_a_tool_hint_gets_no_block_and_records_nothing(
    use_plugins: Callable[..., None], monkeypatch: pytest.MonkeyPatch
) -> None:
    use_plugins(StartupBlocksPlugin(), ToolUsagePlugin())
    monkeypatch.setenv(FRONTEND_ENV_KEY, Kiro.name)
    set_protocol(KiroProtocol())
    spec = get_protocol().frontend_spec
    assert spec is not None
    assert _tool_hint(Kiro) is None
    use("s1", "memory", "read_graph")

    assert start() == []
    assert top_tools(spec.name, 5, time.time()) == []
