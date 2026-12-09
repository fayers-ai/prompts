from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any
from unittest.mock import patch

from llm_prompts.pi.cleanup.herdsman import remove_stale_herdsman_dirs

if TYPE_CHECKING:
    from pathlib import Path


def _left_after(tmp_path: Path, packages: list[Any]) -> set[str]:
    checkouts = {}
    for name in ("llm-prompts", "cline-hooks", "mcp-memory", "other"):
        (tmp_path / name / ".pi-herdsman").mkdir(parents=True)
        checkouts[name] = tmp_path / name
    (tmp_path / "settings.json").write_text(json.dumps({"packages": packages}))
    with patch("llm_prompts.pi.cleanup.herdsman._pi_agent_dir", return_value=tmp_path):
        remove_stale_herdsman_dirs(checkouts)
    return {path.parent.name for path in tmp_path.glob("*/.pi-herdsman")}


def test_removes_it_from_the_tool_checkouts_when_herdsman_is_not_installed(
    tmp_path: Path,
) -> None:
    assert _left_after(tmp_path, ["npm:pi-context-usage@1.0.0"]) == {"other"}


def test_keeps_it_while_pi_settings_list_herdsman(tmp_path: Path) -> None:
    left = _left_after(tmp_path, [{"source": "npm:pi-herdsman@0.47.1"}])
    assert left == {"llm-prompts", "cline-hooks", "mcp-memory", "other"}
