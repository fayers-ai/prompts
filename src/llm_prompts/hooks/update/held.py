"""Name the sources an automatic update holds at their installed versions."""

from __future__ import annotations

from typing import TYPE_CHECKING

from llm_prompts.common.cli.display_name import display_name

if TYPE_CHECKING:
    from collections.abc import Iterable

_REASONS = {
    "session": "a live agent session holds its checkout. "
    "Run `fai-prompts update` once that session ends.",
    "local-changes": "its checkout has unpushed commits or edits, "
    "which an update would reset. "
    "Push or drop them, then run `fai-prompts update`.",
}


def hold_name(identity: list[str]) -> str:
    """Return the ``update --hold`` value for a source.

    Returns:
        The name, with a ``plugin:`` prefix for a plugin.
    """
    return f"plugin:{identity[0]}" if identity[-1:] == ["plugin"] else identity[0]


def held_notes(
    holds: Iterable[tuple[str, str]], failures: Iterable[object], started: bool
) -> list[str]:
    """Return a note for each source the update holds.

    Args:
        holds: The kind and ``update --hold`` name of each held checkout.
        failures: The update check failures, each with a ``source`` identity.
        started: Whether the update started, and so holds each failed source.

    Returns:
        The note lines.
    """
    holds = list(holds)
    notes = [(name, _REASONS[kind]) for kind, name in holds]
    if started:
        seen = {name for _, name in holds}
        notes += [
            (name, str(failure))
            for failure in failures
            if (source := getattr(failure, "source", None))
            if (name := hold_name(source)) not in seen
        ]
    return [
        f"[{display_name(name.removeprefix('plugin:'))}] "
        f"held at its installed version: {reason}"
        for name, reason in notes
    ]
