"""Test doubles for the nudge plugin tests."""

from __future__ import annotations

from dataclasses import dataclass
import json
import sys
from typing import TYPE_CHECKING, Any, ClassVar, NoReturn

from cline_hooks.core.frontend import FrontendSpec
from cline_hooks.core.hook.models import HOOK_INPUTS, HookInput
from cline_hooks.core.host.transcript import TranscriptReader
from cline_hooks.core.protocol import (
    HookRegistration,
    Protocol,
    RawPayload,
)
from cline_hooks.core.vocabulary import CanonicalHook, CanonicalTool

if TYPE_CHECKING:
    from collections.abc import Mapping


class CanonicalProtocol(Protocol):
    """Test double that parses payloads already in the canonical shape and answers in JSON."""

    supported_hooks: ClassVar[Mapping[CanonicalHook, HookRegistration]] = {
        hook: HookRegistration(hook.value) for hook in CanonicalHook
    }
    tool_map: ClassVar[Mapping[str, CanonicalTool]] = {
        "new_task": CanonicalTool.SPAWN_AGENT,
        "subagent": CanonicalTool.SPAWN_AGENT,
    }

    @classmethod
    def detect(cls, payload: RawPayload) -> bool:
        return payload.data is not None and "hookName" in payload.data

    def parse(self, payload: RawPayload) -> HookInput:
        data: dict[str, Any] = (
            payload.data if payload.data is not None else json.loads(payload.raw)
        )
        return HOOK_INPUTS.get(data.get("hookName", ""), HookInput).build(data)

    def allow(
        self, message: str | None = None, *, system_message: str | None = None
    ) -> NoReturn:
        result: dict[str, object] = {"cancel": False}
        if message is not None:
            result["contextModification"] = message
        print(json.dumps(result), end="")
        sys.exit(0)

    def block(self, message: str) -> NoReturn:
        print(json.dumps({"cancel": True, "errorMessage": message}), end="")
        sys.exit(0)


CanonicalProtocol.frontend_spec = FrontendSpec(
    name="canonical", display_name="Canonical", protocol=CanonicalProtocol
)


@dataclass
class StubTranscript(TranscriptReader):
    """A scriptable transcript reader that answers empty without a path."""

    tokens: int | None = None
    text: str = ""
    subagent_tokens: int | None = None
    subagent_report_text: str = ""

    def context_tokens(self, transcript_path: str) -> int | None:
        """Return the scripted token count.

        Returns:
            The scripted count when a transcript is named, otherwise None.
        """
        return self.tokens if transcript_path else None

    def turn_assistant_text(self, transcript_path: str) -> str:
        """Return the scripted assistant text.

        Returns:
            The scripted text when a transcript is named, otherwise "".
        """
        return self.text if transcript_path else ""

    def subagent_context_tokens(
        self, transcript_path: str, agent_id: str
    ) -> int | None:
        """Return the scripted subagent token count.

        Returns:
            The scripted count when a transcript and agent id are named,
            otherwise None.
        """
        return self.subagent_tokens if transcript_path and agent_id else None

    def subagent_report(self, transcript_path: str, agent_id: str) -> str:
        """Return the scripted subagent report.

        Returns:
            The scripted report when a transcript and agent id are named,
            otherwise "".
        """
        return self.subagent_report_text if transcript_path and agent_id else ""
