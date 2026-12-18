"""Cline-hooks plugin that warns when a checkout of an own repo is behind its remote."""

from __future__ import annotations

from pathlib import Path

from cline_hooks.core.plugin import HooksPlugin, hookimpl

from llm_prompts.config.settings import configured_list
from llm_prompts.config.values.repos import is_own
from llm_prompts.git.fetch.fresh import behind_note, remote_path
from llm_prompts.guards.session.startup_blocks import StartupBlock


class FreshCheckoutBlock(HooksPlugin):
    """Warns at session start about an own repo checkout that is behind."""

    @hookimpl
    def startup_blocks(self, workspace_roots: list[str]) -> list[StartupBlock]:
        """Return a block naming each behind own-repo checkout, or none."""
        patterns = configured_list("work.own_repos")
        notes = []
        for root in workspace_roots:
            repo = Path(root)
            path = remote_path(repo)
            note = behind_note(repo) if path and is_own(path, patterns) else None
            if note:
                notes.append(note)
        if not notes:
            return []
        text = (
            "\n".join(notes) + "\nFetch and fast-forward it before reading its files."
        )
        return [
            StartupBlock(
                title="Checkout behind its remote",
                replaces="check whether the checkout is current",
                body=lambda _: text,
                order=6,
            )
        ]
