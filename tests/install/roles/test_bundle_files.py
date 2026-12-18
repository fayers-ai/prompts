"""The role bundle files an agent writes come from its own table."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock, patch

from llm_prompts.install import _install_pi_lead_rules

if TYPE_CHECKING:
    from pathlib import Path


def test_install_writes_the_files_the_agent_table_names(tmp_path: Path) -> None:
    class Custom:
        name = "custom"
        ROLE_BUNDLE_FILES = (
            ("MAIN.md", False, False, False),
            ("SUB.md", True, False, False),
        )

        def dest_dir(self, _sub: str) -> Path:
            return tmp_path

    agent: Any = Custom()
    bundle = MagicMock()
    bundle.lead_text.side_effect = lambda delegate, reader, writer: f"d={delegate}"
    bundle.conditional_names.return_value = []
    with patch("llm_prompts.render.manifest.write_rendered_rules"):
        installed = _install_pi_lead_rules(agent, bundle)
    assert installed == {"MAIN.md", "SUB.md"}
    assert (tmp_path / "SUB.md").read_text() == "d=True"
