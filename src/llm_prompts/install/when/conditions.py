"""Parsing and install-time resolution of ``load_when`` conditions."""

from __future__ import annotations

from typing import TYPE_CHECKING

from fai_core import ConditionKind, FrontendCapability, ToolRole

from llm_prompts import frontends
from llm_prompts.render.core.frontend import frontend_has_tool_role
from llm_prompts.render.core.models import frontend_cross_author_delegates

if TYPE_CHECKING:
    from fai_core import Frontend

FRONTEND_KINDS = ("has", "tool-role", "author-differs")
LOAD_WHEN_KINDS = ("env", "tool", *FRONTEND_KINDS)
_CROSS_AUTHOR_DELEGATES = "cross-author-delegates"


def any_members(condition: str) -> list[str] | None:
    """Return the members of an ``any:<a>|<b>`` condition, or None for another kind."""
    kind, _, value = condition.partition(":")
    return value.split("|") if kind == "any" else None


def install_decided(condition: str) -> bool:
    """Return whether install decides a condition.

    Those are ``env:``, ``tool:``, ``has:``, ``tool-role:``, ``author-differs:`` and an
    ``any:`` of them.
    """
    members = any_members(condition)
    return (
        all(install_decided(m) for m in members)
        if members
        else (condition.partition(":")[0] in LOAD_WHEN_KINDS)
    )


def frontend_decided(condition: str) -> bool:
    """Return whether a condition or an ``any:`` member of it needs the frontend."""
    members = any_members(condition)
    return (
        any(frontend_decided(m) for m in members)
        if members
        else condition.partition(":")[0] in FRONTEND_KINDS
    )


def well_formed(condition: str) -> bool:
    """Return whether every condition of a value-taking kind has a value."""
    kind, _, value = condition.partition(":")
    if kind == "any":
        return all(m and well_formed(m) for m in value.split("|"))
    return kind not in LOAD_WHEN_KINDS or bool(value)


def _frontend_holds(condition: str, frontend: type[Frontend]) -> bool:
    """Return whether a ``has:`` or ``tool-role:`` condition holds for a frontend.

    ``has:cross-author-delegates`` reads the same facts as the
    ``cross_author_delegates()`` template global.

    Returns:
        True when the frontend has the capability, or a tool for the role.

    Raises:
        ValueError: The value names no capability or tool role.
    """
    kind, _, value = condition.partition(":")
    if kind == "has" and value == _CROSS_AUTHOR_DELEGATES:
        return frontend_cross_author_delegates(frontend)
    enum = FrontendCapability if kind == "has" else ToolRole
    try:
        member = enum(value)
    except ValueError:
        derived = [_CROSS_AUTHOR_DELEGATES] if kind == "has" else []
        raise ValueError(
            f"invalid load_when '{condition}' - use one of "
            + ", ".join([*(m.value for m in enum), *derived])
        ) from None
    if isinstance(member, ToolRole):
        return frontend_has_tool_role(frontend, member)
    return frontend.has(member)


def _author_differs(condition: str, frontend: type[Frontend]) -> bool:
    """Return whether an ``author-differs:`` condition holds for a frontend.

    Returns:
        True when the two frontends reach no model of a shared author.

    Raises:
        ValueError: The value names no frontend.
    """
    other = frontends.load().get(condition.partition(":")[2])
    if other is None:
        raise ValueError(
            f"invalid load_when '{condition}' - use one of "
            + ", ".join(frontends.names())
        )
    return not frontend.model_authors() & other.model_authors()


def _resolve_one(condition: str, frontend: type[Frontend]) -> tuple[bool, str | None]:
    """Resolve one condition, with ``any:`` members that fail at install dropped.

    Returns:
        Whether it holds at install, and the condition left for the session.
    """
    if (members := any_members(condition)) is not None:
        results = [_resolve_one(m, frontend) for m in members]
        if any(holds and left is None for holds, left in results):
            return True, None
        left = [session for holds, session in results if holds and session]
        if not left:
            return False, None
        return True, left[0] if len(left) == 1 else "any:" + "|".join(left)
    kind = condition.partition(":")[0]
    if kind in FRONTEND_KINDS:
        holds = _author_differs if kind == "author-differs" else _frontend_holds
        return holds(condition, frontend), None
    if kind in LOAD_WHEN_KINDS:
        from llm_prompts.install import _install_holds

        return _install_holds(condition), None
    return True, condition


def resolve(conditions: list[str], frontend: type[Frontend]) -> tuple[bool, str | None]:
    """Resolve ``load_when`` conditions at install time for a frontend.

    Replaces each ``has:``, ``tool-role:`` and ``author-differs:`` item with its
    result, simplifies each ``any:`` and checks each ``env:`` and ``tool:`` item.

    Args:
        conditions: The ``load_when`` items.
        frontend: The frontend being installed.

    Returns:
        False and None when an install-decided condition fails, else True and the
        one condition left for the session, or None.

    Raises:
        ValueError: A ``has:``, ``tool-role:`` or ``author-differs:`` value names no
            capability, role or frontend.
    """
    session = None
    for condition in conditions:
        holds, left = _resolve_one(condition, frontend)
        if not holds:
            return False, None
        session = session or left
    return True, session


def session_checks(conditions: list[str], frontend: type[Frontend]) -> bool:
    """Return whether a frontend's session can check what install leaves of conditions.

    Args:
        conditions: The ``load_when`` items.
        frontend: The frontend being installed.

    Returns:
        False when the condition left for the session, or an ``any:`` member of it,
        is of a ``ConditionKind`` kind missing from the frontend's ``condition_kinds``.
    """
    _, left = resolve(conditions, frontend)
    if left is None:
        return True
    missing = {
        kind.partition(":")[0]
        for kind in ConditionKind
        if kind not in frontend.condition_kinds
    }
    return all(
        member.partition(":")[0] not in missing
        for member in any_members(left) or [left]
    )
