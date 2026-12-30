"""An installed overlay package that a hook process discovers."""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

from support.install.core_tree import write_tree

if TYPE_CHECKING:
    from pathlib import Path

    import pytest


def overlay_rule(site: Path, monkeypatch: pytest.MonkeyPatch, text: str) -> Path:
    """Put an overlay package holding one rule on PYTHONPATH.

    Returns:
        The rule's path.
    """
    rule = "acme_overlay/prompts/shared/rules/acme.md"
    write_tree(
        site,
        {
            "acme_overlay/__init__.py": "",
            rule: text,
            "acme_overlay-1.dist-info/entry_points.txt": (
                "[llm_prompts]\nacme = acme_overlay\n"
            ),
        },
    )
    paths = [str(site), os.environ.get("PYTHONPATH", "")]
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join(filter(None, paths)))
    return site / rule
