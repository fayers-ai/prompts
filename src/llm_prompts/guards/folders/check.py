"""Print the folders a change fills to the file limit, as the push check does.

Run ``python -m llm_prompts.guards.folders.check [BASE]``.
BASE defaults to ``origin/HEAD``.
Exit 1 when a folder is flagged, 0 otherwise, also when BASE is missing.
"""

from __future__ import annotations

from pathlib import Path
import sys

from llm_prompts.git.main_sync import run_git
from llm_prompts.guards.quality_limits import _crowded_folders

DEFAULT_BASE = "origin/HEAD"


def folder_findings(cwd: Path, base: str = DEFAULT_BASE) -> list[str]:
    """Return one line per folder a file added since ``base`` fills to the limit."""
    top = run_git(cwd, "rev-parse", "--show-toplevel")
    merged = run_git(cwd, "merge-base", base, "HEAD")
    if top.returncode or merged.returncode:
        return []
    repo = Path(top.stdout.strip())
    point = merged.stdout.strip()
    changed = run_git(repo, "diff", "--name-only", "--diff-filter=d", point)
    untracked = run_git(repo, "ls-files", "--others", "--exclude-standard")
    files = sorted(set(f"{changed.stdout}\n{untracked.stdout}".split()))
    return _crowded_folders(repo, files, point)


def main(argv: list[str]) -> int:
    """Print the findings and return 1 when there are any, else 0.

    Returns:
        The process exit code.
    """
    findings = folder_findings(Path.cwd(), *argv[:1])
    if findings:
        sys.stdout.write("\n".join(findings) + "\n")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
