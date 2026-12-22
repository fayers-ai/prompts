from __future__ import annotations

import json
from typing import TYPE_CHECKING, cast
from unittest.mock import patch

from cline_hooks.core.hook.response import emit
from cline_hooks.core.protocol import RawPayload
from cline_hooks.handlers.hooks.pre_tool_use import handle_pre_tool_use
import pytest
from support.hooks.plugin_fixtures import (  # ruff: ignore[unused-import]
    CanonicalProtocol,
    canonical_state,
    mocker,
    use_plugins,
)

from llm_prompts.guards.edits.managed_files import ManagedFilesPlugin, _is_managed_path

if TYPE_CHECKING:
    from collections.abc import Callable

    from cline_hooks.core.hook.models import HookInputPreToolUse
    from pytest_mock import MockerFixture

_BASE = {
    "clineVersion": "1.0.0",
    "timestamp": "0",
    "taskId": "task-1",
    "userId": "user-1",
    "workspaceRoots": [],
    "hookName": "PreToolUse",
}


def _run(tool_name: str, parameters: dict[str, object]) -> dict[str, object] | None:
    hook = cast(
        "HookInputPreToolUse",
        CanonicalProtocol().parse(
            RawPayload.from_stdin(
                json.dumps(
                    {
                        **_BASE,
                        "preToolUse": {"toolName": tool_name, "parameters": parameters},
                    }
                )
            )
        ),
    )
    output: list[str] = []
    try:
        with patch("builtins.print", side_effect=lambda s, **kw: output.append(s)):
            outcome = handle_pre_tool_use(hook)
            if outcome.message is not None:
                emit(outcome)
    except SystemExit:
        pass
    return cast("dict[str, object]", json.loads(output[0])) if output else None


class TestManagedFileWriteGuard:
    _MANAGED_FILE = "/Users/test/.claude/rules/managed-rule.md"

    @pytest.fixture(autouse=True)
    def _mock_managed_files(
        self, canonical_state: None, use_plugins: Callable[..., None]
    ) -> None:
        use_plugins(ManagedFilesPlugin())
        import llm_prompts.guards.edits.managed_files as module

        module._managed_files = {self._MANAGED_FILE}

    def test_is_managed_path_returns_true_for_managed_file(self) -> None:
        assert _is_managed_path(self._MANAGED_FILE) is True

    def test_is_managed_path_returns_false_for_unmanaged(self) -> None:
        assert _is_managed_path("/some/random/file.md") is False

    def test_is_managed_path_returns_false_for_unmanaged_in_same_dir(self) -> None:
        assert _is_managed_path("/Users/test/.claude/rules/my-custom-rule.md") is False

    def test_is_managed_path_handles_invalid_path(self) -> None:
        assert _is_managed_path("") is False

    def test_replace_in_file_blocked_for_managed_file(self) -> None:
        result = _run(
            "replace_in_file",
            {
                "path": self._MANAGED_FILE,
                "diff": "------- SEARCH\n=======\nnew\n+++++++ REPLACE",
            },
        )
        assert result is not None
        assert "source file" in cast("str", result.get("errorMessage", "")).lower()

    def test_replace_in_file_allowed_for_unmanaged_file(self) -> None:
        result = _run(
            "replace_in_file",
            {
                "path": "/Users/test/.claude/rules/my-custom-rule.md",
                "diff": "------- SEARCH\n=======\nnew\n+++++++ REPLACE",
            },
        )
        assert (
            result is None
            or "source file" not in cast("str", result.get("errorMessage", "")).lower()
        )

    def test_write_to_file_blocked_for_managed_file(self) -> None:
        result = _run(
            "write_to_file",
            {"path": self._MANAGED_FILE, "content": "# overwrite"},
        )
        assert result is not None
        assert "source file" in cast("str", result.get("errorMessage", "")).lower()

    def test_edit_of_several_files_blocked_for_a_managed_one(self) -> None:
        unmanaged = "/Users/test/.claude/rules/my-custom-rule.md"
        result = _run(
            "replace_in_file",
            {"path": unmanaged, "paths": [unmanaged, self._MANAGED_FILE]},
        )
        assert result is not None
        assert self._MANAGED_FILE in cast("str", result.get("errorMessage", ""))

    def test_edit_blocked_message_names_resolved_source(
        self, mocker: MockerFixture
    ) -> None:
        mocker.patch(
            "llm_prompts.guards.edits.managed_files._get_source_impl",
            return_value="/src/rules/managed-rule.md",
        )
        result = _run(
            "replace_in_file",
            {
                "path": self._MANAGED_FILE,
                "diff": "------- SEARCH\n=======\nnew\n+++++++ REPLACE",
            },
        )
        assert result is not None
        assert "/src/rules/managed-rule.md" in cast(
            "str", result.get("errorMessage", "")
        )

    def test_edit_blocked_message_falls_back_when_source_unresolved(
        self, mocker: MockerFixture
    ) -> None:
        mocker.patch(
            "llm_prompts.guards.edits.managed_files._get_source_impl", return_value=None
        )
        result = _run(
            "replace_in_file",
            {
                "path": self._MANAGED_FILE,
                "diff": "------- SEARCH\n=======\nnew\n+++++++ REPLACE",
            },
        )
        assert result is not None
        assert cast("str", result.get("errorMessage", "")) == (
            f"{self._MANAGED_FILE} is managed by llm-prompts. MUST edit the source file "
            "instead, then run `fai-prompts update`."
        )

    def test_edit_blocked_message_falls_back_when_source_resolution_raises(
        self, mocker: MockerFixture
    ) -> None:
        mocker.patch(
            "llm_prompts.guards.edits.managed_files._get_source_impl",
            side_effect=RuntimeError("boom"),
        )
        result = _run(
            "replace_in_file",
            {
                "path": self._MANAGED_FILE,
                "diff": "------- SEARCH\n=======\nnew\n+++++++ REPLACE",
            },
        )
        assert result is not None
        assert cast("str", result.get("errorMessage", "")) == (
            f"{self._MANAGED_FILE} is managed by llm-prompts. MUST edit the source file "
            "instead, then run `fai-prompts update`."
        )
