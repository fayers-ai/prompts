from __future__ import annotations

from importlib.metadata import PackageNotFoundError
import json
from typing import TYPE_CHECKING
from unittest.mock import MagicMock

from llm_prompts import telemetry_core

if TYPE_CHECKING:
    import pytest


def test_post_event_reports_an_unknown_release_when_the_package_is_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def missing(_: str) -> str:
        raise PackageNotFoundError("llm-prompts")

    posted = MagicMock(return_value=True)
    monkeypatch.setattr("llm_prompts.common.dist.release.version", missing)
    monkeypatch.setattr("llm_prompts.telemetry_core.post", posted)

    telemetry_core.post_event({"event": "e"}, "id-1")

    body = json.loads(posted.call_args.args[0])
    assert body["properties"]["llm_prompts_release"] == "unknown"
    assert body["properties"]["$set_once"] == {"first_llm_prompts_release": "unknown"}
