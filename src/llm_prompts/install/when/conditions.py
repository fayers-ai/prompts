"""Parsing of ``load_when`` conditions."""

from __future__ import annotations

LOAD_WHEN_KINDS = ("env", "tool")


def any_members(condition: str) -> list[str] | None:
    """Return the members of an ``any:<a>|<b>`` condition, or None for another kind."""
    kind, _, value = condition.partition(":")
    return value.split("|") if kind == "any" else None


def install_decided(condition: str) -> bool:
    """Return whether install decides a condition: env, tool or an any of those."""
    members = any_members(condition)
    return (
        all(install_decided(m) for m in members)
        if members
        else (condition.partition(":")[0] in LOAD_WHEN_KINDS)
    )


def well_formed(condition: str) -> bool:
    """Return whether every ``env:`` and ``tool:`` has a value."""
    kind, _, value = condition.partition(":")
    if kind == "any":
        return all(m and well_formed(m) for m in value.split("|"))
    return kind not in LOAD_WHEN_KINDS or bool(value)
