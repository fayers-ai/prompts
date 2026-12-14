"""Core prompts, guards and settings suit any repo and user, not only the fai repos."""

from __future__ import annotations

from fnmatch import fnmatch
from pathlib import Path
import re

import llm_prompts
from llm_prompts.config.settings import SETTINGS
from llm_prompts.tools.repos import OWNER, REPO_NAMES

_SRC = Path(llm_prompts.__file__).parent
_ROOTS = (_SRC / "prompts", _SRC / "guards", _SRC / "config")

_CHECKS = {
    "fai name": re.compile(rf"\b{re.escape(OWNER)}\b|fayers-default"),
    "llm-prompts skill part": re.compile(
        r"`llm-prompts` skill(?:'s)? `(?!edit\.md|setup\.md|issue-rules\.md)"
    ),
    "origin/main": re.compile(r"\borigin/main\b"),
    # files that only the fai CI repo's own layout holds
    "fai CI file": re.compile(r"\b(?:shared-files|repo-settings)\.json\b"),
}

# Paths, relative to `src/llm_prompts`, that may match a check. The llm-prompts
# skill serves only its own contributors, and its `edit.md`, `setup.md` and
# `issue-rules.md` parts apply their own scope.
_ALLOWED: dict[str, tuple[str, ...]] = {
    "fai name": (),
    "llm-prompts skill part": (
        "prompts/shared/skills/git-usage/SKILL.md",
        "prompts/shared/skills/lead/SKILL.md",
        "prompts/shared/skills/session-end/SKILL.md",
    ),
    "origin/main": (
        "prompts/shared/skills/llm-prompts/*",
        # names the default-branch equivalent
        "prompts/claude-code/skills/background-agents/SKILL.md",
        # an example ref in a tool description
        "prompts/pi/extensions/pi-context/forks/params.ts",
    ),
    "fai CI file": (),
}


def _hits() -> dict[str, set[str]]:
    found: dict[str, set[str]] = {name: set() for name in _CHECKS}
    for root in _ROOTS:
        for path in root.rglob("*"):
            if not path.is_file() or path.suffix not in {
                ".md",
                ".py",
                ".ts",
                ".js",
                ".json",
            }:
                continue
            text = path.read_text(encoding="utf-8")
            relative = path.relative_to(_SRC).as_posix()
            for name, pattern in _CHECKS.items():
                if pattern.search(text):
                    found[name].add(relative)
    return found


def test_core_prompts_and_guards_name_no_fai_repo_or_fixed_branch() -> None:
    unexpected = {
        name: sorted(
            path
            for path in paths
            if not any(fnmatch(path, glob) for glob in _ALLOWED[name])
        )
        for name, paths in _hits().items()
    }
    assert unexpected == {name: [] for name in _CHECKS}, (
        "Core prompts must hold for any repo: scope the line to the fai repos "
        "through config, or add an allowlist entry here with its reason."
    )


def test_every_allowlist_entry_still_matches() -> None:
    hits = _hits()
    stale = {
        name: [
            glob
            for glob in globs
            if not any(fnmatch(path, glob) for path in hits[name])
        ]
        for name, globs in _ALLOWED.items()
    }
    assert stale == {name: [] for name in _ALLOWED}, (
        "Drop allowlist entries whose file no longer matches."
    )


def test_no_setting_defaults_to_the_fai_repos() -> None:
    fai = {OWNER, *(f"{OWNER}/{name}" for name in REPO_NAMES)}
    derived = []
    for setting in SETTINGS:
        values = (
            setting.default
            if isinstance(setting.default, tuple)
            else (setting.default,)
        )
        if fai & {str(value) for value in values}:
            derived.append(f"{setting.table}.{setting.key}")
    assert derived == []
