"""Cline-hooks plugin that gives a Claude Code headless run the headless rule."""

from __future__ import annotations

import os
from pathlib import Path

from cline_hooks.core.plugin import HooksPlugin, hookimpl

from llm_prompts.guards.session.startup_blocks import StartupBlock

from .reinstall import _HEADLESS_ENTRYPOINTS

_HEADLESS_RULE = Path(__file__).parents[1] / "prompts/shared/rules/headless.md"


class HeadlessBlock(HooksPlugin):
    """Injects the headless rule into a Claude Code headless run."""

    @hookimpl
    def startup_blocks(self, workspace_roots: list[str]) -> list[StartupBlock]:
        """Return the headless rule block, or none in an interactive run."""
        if os.environ.get("CLAUDE_CODE_ENTRYPOINT") not in _HEADLESS_ENTRYPOINTS:
            return []
        from llm_prompts.render.template import split_frontmatter

        split = split_frontmatter(_HEADLESS_RULE.read_text(encoding="utf-8"))
        text = (split[1] if split else "").strip()
        return [
            StartupBlock(
                title="Headless run",
                replaces="apply the headless rule",
                body=lambda _: text,
                order=5,
            )
        ]
