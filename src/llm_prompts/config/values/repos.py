"""Match a repo against the ``work.own_repos`` patterns."""

from __future__ import annotations

from fnmatch import fnmatchcase
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable


def is_own(repo: str, patterns: Iterable[str]) -> bool:
    """Report whether a pattern matches the repo, as written or in a remote form.

    ``repo`` is a remote string, an ``owner/repo`` slug, a ``host/path`` or a
    project name.

    Returns:
        True for an own repo.
    """
    forms = {repo}
    if repo.count("/") == 1:
        forms |= {
            f"github.com/{repo}",
            f"https://github.com/{repo}",
            f"git@github.com:{repo}",
        }
    else:
        forms.add(f"https://{repo}")
    return any(
        fnmatchcase(form.lower(), pattern.lower())
        for pattern in patterns
        for form in forms
    )
