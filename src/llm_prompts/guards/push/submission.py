"""The prompt directories, and whether a submission command asks for help."""

from __future__ import annotations

from pathlib import Path

_PROMPTS = Path(__file__).parent.parent.parent / "prompts"
_GH_PR_SWITCHES = {
    "--draft",
    "--dry-run",
    "--editor",
    "--fill",
    "--fill-first",
    "--fill-verbose",
    "--no-maintainer-edit",
    "--web",
}
_GH_PR_SHORT_SWITCHES = "defw"


def prompt_roots() -> list[Path]:
    """Return the prompt directories, overlays first, then core."""
    from llm_prompts.install import _discover_overlay_paths

    return [*_discover_overlay_paths(quiet=True), _PROMPTS]


def asks_help(name: str, words: list[str], position: int) -> bool:
    """Return whether the submission command requests help."""
    if words[position : position + 1] in (["--help"], ["-h"]):
        return True
    if name == "git":
        return False
    if name != "gh" or words[:2] != ["pr", "create"]:
        return "--help" in words[position:]
    rest = iter(words[position:])
    for word in rest:
        if word == "--":
            break
        if word == "--help":
            return True
        if word.startswith("--") and word not in _GH_PR_SWITCHES and "=" not in word:
            next(rest, None)
        elif word.startswith("-") and not word.startswith("--"):
            # A value-taking letter consumes the group suffix or the next word.
            short = word[1:].lstrip(_GH_PR_SHORT_SWITCHES)
            if len(short) == 1:
                next(rest, None)
    return False
