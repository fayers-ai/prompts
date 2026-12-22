"""Files name the tools `fai-prompts`, `fai-hooks` and `fai-memory`, not old names."""

from __future__ import annotations

import argparse
from pathlib import Path
import re
import shutil
import subprocess

import pytest

from llm_prompts.commands.parser import build_parser

_ROOT = Path(__file__).parents[2]

_MEMORY_COMMANDS = (
    "setup-service|restart|dream|audit|restore|dev|embed|export|import|install|teardown"
)
_SKIPPED = ("uv.lock", "pnpm-lock.yaml", "CHANGELOG.md")

# Files that still hold an old name, so later PRs can shrink the list.
# A file with no hit left fails the test and leaves the list.
# The package names `cline-hooks`, `llm-prompts` and `mcp-memory` stay by design,
# so the check ignores them. It flags the `cline-hook` command and the old
# `llm-prompts <command>` and `mcp-memory <command>` forms.
_ALLOWED = frozenset(
    {
        "docs/pi.md",
        "docs/reference.md",
        "src/llm_prompts/guards/worktree/checkout_lock.py",
        "tests/benchmark/test_bench_variant.py",
        "tests/eta/test_report.py",
        "tests/guards/session/test_handoff_ack.py",
        "tests/guards/test_fails_closed.py",
        "tests/guards/worktree/test_checkout_lock.py",
        "tests/test_commit_guard.py",
        "tests/test_install.py",
        "tests/test_install_pi.py",
        "tests/ts/eta/table-file.ts",
        "tests/ts/failure-watch.test.ts",
        "tests/ts/work/watch/watched.test.ts",
    }
)

# Files that keep an old name for good, with why.
_EXEMPT = {
    "AGENTS.md": "the rule text names the old names to ban them",
    "src/llm_prompts/install/__init__.py": (
        "fallback for older installs that still call `cline-hook`"
    ),
    "src/llm_prompts/benchmark/cell/audit.py": (
        "regexes that match both the old and the new name"
    ),
    "src/llm_prompts/prompts/pi/extensions/failure-watch.ts": (
        "regexes that match both the old and the new name"
    ),
    "docs/design/fai/uv-workspace-monorepo.md": (
        "table that maps old names to new ones"
    ),
    "src/llm_prompts/prompts/pi/seed/extensions/pi-permission-system/config.json": (
        "permission rules that keep covering installs that still call the old name"
    ),
}
# Files synced from the CI repo. That repo fixes their old names.
_SYNCED = re.compile(
    r"\.github/(instructions/.*\.instructions\.md|AGENTS\.shared\.md"
    r"|workflows/copilot-setup-steps\.yml)$"
    r"|^src/llm_prompts/(repos\.json|tool_paths\.py)$"
    r"|^tests/test_shared_tool_paths\.py$"
)
_SELF = "tests/defaults/test_tool_names.py"


def _files() -> list[str]:
    out = subprocess.run(
        [shutil.which("git") or "git", "ls-files"],
        cwd=_ROOT,
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return sorted(out.splitlines())


def _commands() -> list[str]:
    parser, _, _ = build_parser(argparse.ArgumentParser(add_help=False))
    kind = argparse._SubParsersAction
    return sorted(next(a for a in parser._actions if isinstance(a, kind)).choices)


def _pattern(commands: list[str]) -> re.Pattern[str]:
    names = "|".join(re.escape(name) for name in commands)
    return re.compile(
        rf"\bllm-prompts +(?:{names})\b|\brun llm-prompts\b"
        rf"|\bcline-hook\b|\[llm-prompts\]|\bmcp-memory +(?:{_MEMORY_COMMANDS})\b"
    )


def _hits(pattern: re.Pattern[str], text: str) -> list[str]:
    return [
        f"{n}: {line.strip()[:100]}"
        for n, line in enumerate(text.splitlines(), 1)
        if pattern.search(line)
    ]


def test_pattern_matches_old_names_only() -> None:
    pattern = _pattern(["contribute"])

    assert pattern.search("run `llm-prompts contribute ready`")
    assert pattern.search("the cline-hook command")
    assert pattern.search("[llm-prompts] update available")
    assert pattern.search("`mcp-memory install pi`")
    assert not pattern.search("the `llm-prompts` skill")
    assert not pattern.search("mcp-memory is a server")
    assert not pattern.search("the cline-hooks package")


@pytest.mark.real_io
def test_old_names_stay_inside_the_allowlist() -> None:
    pattern = _pattern(_commands())
    files = _files()
    found: dict[str, list[str]] = {}
    for rel in files:
        path = _ROOT / rel
        skipped = rel in _SKIPPED or rel in _EXEMPT or rel == _SELF
        if skipped or _SYNCED.search(rel) or not path.is_file():
            continue
        try:
            hits = _hits(pattern, path.read_text(encoding="utf-8"))
        except UnicodeDecodeError:
            continue
        if hits:
            found[rel] = hits

    new = {rel: hits for rel, hits in found.items() if rel not in _ALLOWED}
    assert new == {}, "Use fai-prompts, fai-hooks and fai-memory:\n" + "\n".join(
        f"{rel}:{h}" for rel, hits in new.items() for h in hits
    )
    stale = sorted(_ALLOWED - found.keys())
    assert stale == [], f"Remove from _ALLOWED, no old name left: {stale}"
