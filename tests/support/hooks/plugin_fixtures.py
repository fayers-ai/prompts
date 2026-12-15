from __future__ import annotations

from contextlib import ExitStack
from dataclasses import dataclass
import json
import os
from pathlib import Path
import sys
from typing import TYPE_CHECKING, Any, ClassVar, NoReturn
from unittest.mock import patch

from cline_hooks.core.frontend import FrontendSpec
from cline_hooks.core.hook.models import HOOK_INPUTS, HookInput
from cline_hooks.core.host.transcript import TranscriptReader
from cline_hooks.core.plugin import HooksPlugin, plugins_override
from cline_hooks.core.protocol import (
    HookRegistration,
    Protocol,
    RawPayload,
    get_protocol,
    set_protocol,
)
import cline_hooks.core.state as core_state_module
from cline_hooks.core.vocabulary import CanonicalHook, CanonicalTool
from cline_hooks.frontends.pi import PiProtocol
import cline_hooks.state.store as state_store_module
import pytest

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Mapping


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


@pytest.fixture
def stub_transcript(
    monkeypatch: pytest.MonkeyPatch,
) -> Callable[..., StubTranscript]:
    """Swap the active protocol's transcript reader for a scripted stub.

    Returns:
        A callable taking `tokens`, `text`, `subagent_tokens` and/or
        `subagent_report_text` that installs the stub.
    """

    def install(
        *,
        tokens: int | None = None,
        text: str = "",
        subagent_tokens: int | None = None,
        subagent_report_text: str = "",
    ) -> StubTranscript:
        stub = StubTranscript(
            tokens=tokens,
            text=text,
            subagent_tokens=subagent_tokens,
            subagent_report_text=subagent_report_text,
        )
        monkeypatch.setattr(type(get_protocol()), "transcript", stub)
        return stub

    return install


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
def agents_cli(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> Callable[[str], object]:
    """Put a fake `claude` first on PATH, so no test lists the real running agents.

    Returns:
        A callable setting what its `agents --json` prints, `[]` until called.
    """
    folder = tmp_path_factory.mktemp("agents")
    output = folder / "agents.json"
    script = folder / "claude"
    script.write_text(f'#!/bin/sh\n[ "$*" = "agents --json" ] && cat "{output}"\n')
    script.chmod(0o755)
    output.write_text("[]")
    monkeypatch.setenv("PATH", f"{script.parent}{os.pathsep}{os.environ['PATH']}")
    return output.write_text


FAKE_HOME = Path("/fake/home")


@pytest.fixture
def canonical_state(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Reset hook state and run as the canonical test protocol."""
    monkeypatch.setattr(core_state_module, "_context", core_state_module._HookContext())
    monkeypatch.setenv("CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS", "")
    with patch.dict(state_store_module._pending, clear=True):
        set_protocol(CanonicalProtocol())
        yield


class _Mocker:
    """The slice of pytest-mock's `mocker` these tests use, undone at the end of the test."""

    def __init__(self, stack: ExitStack) -> None:
        self._stack = stack
        self.patch = _Patcher(stack)


class _Patcher:
    def __init__(self, stack: ExitStack) -> None:
        self._stack = stack

    def __call__(self, target: str, *args: Any, **kwargs: Any) -> Any:
        return self._stack.enter_context(patch(target, *args, **kwargs))

    def object(self, target: object, attribute: str, *args: Any, **kwargs: Any) -> Any:
        return self._stack.enter_context(
            patch.object(target, attribute, *args, **kwargs)
        )


@pytest.fixture
def mocker() -> Iterator[_Mocker]:
    """Patch with `mocker.patch` and `mocker.patch.object`, undone after the test."""
    with ExitStack() as stack:
        yield _Mocker(stack)


@pytest.fixture(
    params=[
        ({"PI_CONTEXT_CHILD": "h", "PI_CONTEXT_FORK_MODE": "warm"}, True),
        ({"PI_CONTEXT_CHILD": "h", "PI_CONTEXT_FORK_MODE": "from"}, True),
        ({"PI_CONTEXT_CHILD": "h", "PI_CONTEXT_FORK_MODE": "cold"}, False),
        ({"PI_CONTEXT_CHILD": "h", "PI_CONTEXT_FORK_MODE": "resume"}, False),
        ({"PI_CONTEXT_FORK_MODE": "warm"}, False),
        ({}, False),
    ],
    ids=["warm", "from", "cold", "resume", "mode-without-child", "no-fork"],
)
def pi_fork_inherits(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> bool:
    """Run the test as a pi session, once per pi-context fork mode.

    Returns:
        Whether the session starts with its lead's context.
    """
    env: dict[str, str]
    inherits: bool
    env, inherits = request.param
    set_protocol(PiProtocol())
    monkeypatch.delenv("PI_CONTEXT_CHILD", raising=False)
    monkeypatch.delenv("PI_CONTEXT_FORK_MODE", raising=False)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    return inherits
