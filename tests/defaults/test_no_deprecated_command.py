"""Shipped text names `fai-prompts`, not the deprecated `llm-prompts`, to run."""

from __future__ import annotations

import argparse
from pathlib import Path
import re

import llm_prompts
from llm_prompts.commands.parser import build_parser

_SRC = Path(llm_prompts.__file__).parent

# Paths, relative to `src/llm_prompts`, that may name the old command, with why.
_ALLOWED = (
    # permission rules that keep covering installs that still call the old name
    "prompts/pi/seed/extensions/pi-permission-system/config.json",
)


def _commands() -> list[str]:
    """Return the top-level `fai-prompts` command names."""
    parser, _, _ = build_parser(argparse.ArgumentParser(add_help=False))
    kind = argparse._SubParsersAction
    action = next(a for a in parser._actions if isinstance(a, kind))
    return sorted(action.choices)


def _pattern(commands: list[str]) -> re.Pattern[str]:
    names = "|".join(re.escape(name) for name in commands)
    return re.compile(rf"\bllm-prompts +(?:{names})\b|\brun llm-prompts\b")


def _binary_free(path: Path) -> bool:
    return path.is_file() and "__pycache__" not in path.parts


def test_pattern_matches_a_command_run_under_the_old_name() -> None:
    pattern = _pattern(["contribute", "watch"])

    assert pattern.search("run `llm-prompts contribute ready 5`")
    assert pattern.search("never `uv run llm-prompts`")
    assert not pattern.search("the `llm-prompts` skill's `edit.md`")
    assert not pattern.search("llm-prompts watched the clock")


def test_no_shipped_text_runs_the_old_command_name() -> None:
    pattern = _pattern(_commands())
    hits = []
    for path in sorted(_SRC.rglob("*")):
        rel = path.relative_to(_SRC).as_posix()
        if not _binary_free(path) or rel in _ALLOWED:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        hits += [
            f"{rel}:{n}: {line.strip()[:100]}"
            for n, line in enumerate(text.splitlines(), 1)
            if pattern.search(line)
        ]

    assert hits == [], "Name `fai-prompts` as the command:\n" + "\n".join(hits)
