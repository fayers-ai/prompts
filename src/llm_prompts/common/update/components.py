"""Work out how each component of an update ended."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from llm_prompts import telemetry_core

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping, Sequence

_OUTCOME_RANK = {"current": 0, "updated": 1, "held": 2, "failed": 3}
_STAYED = ("held", "failed")


def _reported_name(name: str) -> str:
    """Return a component's tool name, else ``plugin`` or ``overlay``.

    Private source names stay out of the report.

    Returns:
        The name to report.
    """
    if name == "prompts":
        return telemetry_core.OWN
    if name in telemetry_core.TRACKED:
        return name
    return "plugin" if name.startswith("plugin:") else "overlay"


def rows(
    before: Mapping[str, Any],
    after: Mapping[str, Any],
    held: Mapping[str, Sequence[str]],
    changed: Collection[str],
) -> list[dict[str, Any]]:
    """Return one row for each tracked tool and held source.

    A component is ``held`` when asked to stay, ``failed`` when it stayed for
    another reason, ``updated`` when it moved and ``current`` otherwise.

    Args:
        before: The commit of each tool before the update.
        after: The commit of each tool after the update.
        held: The reason code and error kind of each held source, by name.
        changed: The names of the sources the update moved.
    """
    result: list[dict[str, Any]] = []
    for name in dict.fromkeys([*telemetry_core.TRACKED, *held]):
        reason = held[name][0] if name in held else None
        moved = name in changed or before.get(name) != after.get(name)
        outcome = (
            ("held" if reason == "held_on_request" else "failed")
            if reason
            else ("updated" if moved else "current")
        )
        result.append(
            {
                "name": name,
                "from": before.get(name),
                "to": after.get(name),
                "outcome": outcome,
                "reason": reason,
            }
        )
    return result


def stayed(components: Sequence[Mapping[str, Any]]) -> bool:
    """Whether any component is held or failed.

    Returns:
        True when one is.
    """
    return any(row["outcome"] in _STAYED for row in components)


def reported(components: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Return the rows under their reported names, keeping the worst outcome of each."""
    worst: dict[str, dict[str, Any]] = {}
    for row in components:
        key = _reported_name(row["name"])
        if (
            key not in worst
            or _OUTCOME_RANK[row["outcome"]] > _OUTCOME_RANK[worst[key]["outcome"]]
        ):
            worst[key] = {**row, "name": key}
    return list(worst.values())
