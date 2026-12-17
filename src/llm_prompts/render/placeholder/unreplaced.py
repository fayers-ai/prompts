"""Detection of placeholders left after template substitution."""

from __future__ import annotations

import re


def find_unreplaced_variables(content: str) -> list[str]:
    """Find any {{VAR}} placeholders remaining after substitution.

    Args:
        content: Content after variable substitution.

    Returns:
        List of unreplaced variable names.
    """
    return re.findall(r"\{\{(\w+)\}\}", content)
