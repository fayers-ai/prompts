from __future__ import annotations

from dataclasses import dataclass
import logging
from typing import TYPE_CHECKING

from cline_hooks.core.host.transcript import TranscriptReader
from cline_hooks.core.plugin import load_plugins
from cline_hooks.core.protocol import get_protocol, set_protocol
from cline_hooks.frontends.pi import PiProtocol
import pytest

from llm_prompts.guards.delegation.handback_rescue import HandbackRescuePlugin

if TYPE_CHECKING:
    from collections.abc import Callable

_LOGGER = logging.getLogger("test")


@dataclass
class StubTranscript(TranscriptReader):
    """A transcript reader that answers a scripted subagent report."""

    subagent_report_text: str = ""

    def context_tokens(self, transcript_path: str) -> int | None:
        """Return no token count.

        Returns:
            Always None.
        """
        return None

    def turn_assistant_text(self, transcript_path: str) -> str:
        """Return no assistant text.

        Returns:
            Always "".
        """
        return ""

    def subagent_report(self, transcript_path: str, agent_id: str) -> str:
        """Return the scripted report when a transcript and agent id are named.

        Returns:
            The scripted report, or "" without a path or agent id.
        """
        return self.subagent_report_text if transcript_path and agent_id else ""


@pytest.fixture
def stub_transcript(monkeypatch: pytest.MonkeyPatch) -> Callable[..., StubTranscript]:
    monkeypatch.setattr("cline_hooks.core.protocol._active_protocol", None)
    set_protocol(PiProtocol())

    def install(*, subagent_report_text: str = "") -> StubTranscript:
        stub = StubTranscript(subagent_report_text=subagent_report_text)
        monkeypatch.setattr(type(get_protocol()), "transcript", stub)
        return stub

    return install


def _on_hook(hook_name: str = "PostToolUse", **kwargs: object) -> list[str] | None:
    result = HandbackRescuePlugin().on_hook(hook_name, logger=_LOGGER, **kwargs)
    return None if result is None else result.notes


class TestHandbackRescuePlugin:
    def test_emits_the_rescued_report(
        self, stub_transcript: Callable[..., StubTranscript]
    ) -> None:
        stub_transcript(subagent_report_text="the report")
        notes = _on_hook(
            withheld_report_agent_id="agent-abc", transcript_path="session.jsonl"
        )
        expected = (
            "RESCUED SUBAGENT REPORT "
            "(handback withheld by harness, agentId=agent-abc):\nthe report"
        )
        assert notes == [expected]

    def test_silent_when_no_report_was_withheld(
        self, stub_transcript: Callable[..., StubTranscript]
    ) -> None:
        stub_transcript(subagent_report_text="the report")
        assert (
            _on_hook(withheld_report_agent_id="", transcript_path="session.jsonl")
            is None
        )

    def test_silent_without_a_transcript_path(
        self, stub_transcript: Callable[..., StubTranscript]
    ) -> None:
        stub_transcript(subagent_report_text="the report")
        assert (
            _on_hook(withheld_report_agent_id="agent-abc", transcript_path="") is None
        )

    def test_silent_when_the_transcript_holds_no_report(
        self, stub_transcript: Callable[..., StubTranscript]
    ) -> None:
        stub_transcript(subagent_report_text="")
        assert (
            _on_hook(
                withheld_report_agent_id="agent-abc", transcript_path="session.jsonl"
            )
            is None
        )

    def test_silent_for_other_hooks(
        self, stub_transcript: Callable[..., StubTranscript]
    ) -> None:
        stub_transcript(subagent_report_text="the report")
        assert (
            _on_hook(
                "TaskStart",
                withheld_report_agent_id="agent-abc",
                transcript_path="session.jsonl",
            )
            is None
        )

    def test_silent_for_a_failed_tool_that_is_not_an_orphaned_handback(self) -> None:
        assert _on_hook("ToolFailed", orphaned_handback=False) is None

    def test_notes_an_orphaned_handback(self) -> None:
        notes = _on_hook("ToolFailed", orphaned_handback=True)
        assert notes is not None
        assert notes[0].startswith("HANDBACK UNDELIVERABLE")


def test_prompts_plugin_replaces_the_bundled_one() -> None:
    matches = [p for p in load_plugins() if type(p).__name__ == "HandbackRescuePlugin"]
    assert [type(p) for p in matches] == [HandbackRescuePlugin]
