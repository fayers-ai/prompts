"""Small helpers for the CLI commands."""

from __future__ import annotations

from llm_prompts.common.cli.display_name import display_name

from typing import TYPE_CHECKING

from llm_prompts import cli

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence


def _print_held(held: Mapping[str, Sequence[str]]) -> None:
    """Print each source the update left held and the summary of what it skipped."""
    from llm_prompts.tools.auto_update import UPDATED_EXCEPT

    for name in held:
        print(
            f"[{display_name(name)}] held at its current version, so it may not match the "
            "others. Fix the errors above, then rerun `fai-prompts update`."
        )
    if held:
        print(
            UPDATED_EXCEPT
            + ", ".join(
                f"{name} ({cli._HELD_CAUSES.get(reason, reason.replace('_', ' '))})"
                for name, (reason, _) in held.items()
            )
        )


def _print_components(components: Sequence[Mapping[str, object]]) -> None:
    """Print how each component of the update ended, one line each, for the update log."""
    for part in components:
        moved = f" {part['from']} -> {part['to']}" if part["from"] != part["to"] else ""
        why = f": {part['reason']}" if part["reason"] else ""
        print(f"Component {part['name']}: {part['outcome']}{moved}{why}")
