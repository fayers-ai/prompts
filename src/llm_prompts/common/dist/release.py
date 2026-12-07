"""The installed release of llm-prompts."""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError, version

UNKNOWN = "unknown"


def installed_release(package: str) -> str:
    """Return the installed version of a package, or UNKNOWN."""
    try:
        return version(package)
    except PackageNotFoundError:
        return UNKNOWN
