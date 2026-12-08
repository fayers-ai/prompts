"""The open-PR filter of the unrecorded-branch warning."""

from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING

from llm_prompts.common.exit_reason import ExitReason

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping


def without_open_prs(
    branches: list[str], list_open_prs: Callable[[], Iterable[Mapping[str, str]]]
) -> list[str]:
    """Return ``branches`` less open PR heads, or all of them if listing PRs fails."""
    if not branches:
        return branches
    with contextlib.suppress(ExitReason, OSError):
        heads = {pr["headRefName"] for pr in list_open_prs()}
        return [branch for branch in branches if branch not in heads]
    return branches
