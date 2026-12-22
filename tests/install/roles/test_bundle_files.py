"""The role bundle files an agent writes come from the core facts of its frontend."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock, patch

from support.frontends import new_frontend

from llm_prompts.install import _install_pi_lead_rules

if TYPE_CHECKING:
    from pathlib import Path

    import pytest


def test_install_writes_the_files_the_frontend_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    copy = new_frontend(
        monkeypatch, role_bundle_files={"main": "MAIN.md", "delegate": "SUB.md"}
    )

    class Custom:
        name = copy.name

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
