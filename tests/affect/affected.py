"""Pick the tests a change can affect: ``python tests/affect/affected.py python|ts``.

Prints one test path per line, or ``ALL``. ``has py|ts`` prints yes or no
for the static checks. pytest-testmon covers changed Python files.
This map covers what it cannot see: prompt, data and template files, and TS imports.
"""

from __future__ import annotations

from pathlib import Path
import re
import shutil
import subprocess
import sys

ALL = "ALL"
RUN_EVERYTHING = (
    "pyproject.toml",
    "uv.lock",
    "justfile",
    "package.json",
    "pnpm-lock.yaml",
    "tsconfig.json",
    "biome.json",
    "tests/conftest.py",
    "tests/fake_gh.py",
    "tests/worker_share.py",
    "tests/support/",
    "tests/slot/",
    "tests/ts/clean-env.ts",
    "tests/ts/temp-root.mjs",
    "tests/ts/run-with-timeout.mjs",
    "src/llm_prompts/config/",
)
PROMPTS = "src/llm_prompts/prompts/"
PROMPT_CHECKS = re.compile(r"tests/(size|lint)/|test_(prompt_|size_)")
GENERIC_STEMS = {"SKILL", "README", "index", "main"}
IMPORT = re.compile(
    r"""(?:from|import)\s*\(?\s*['"](\.[^'"]*)['"]|import\(\s*['"](\.[^'"]*)['"]"""
)
SUFFIXES = ("", ".ts", ".js", ".mjs", "/index.ts", "/index.js")


def changed_files(root: Path) -> list[str]:
    """Files changed since the upstream branch, uncommitted, or untracked.

    Returns:
        The changed paths, relative to the repo root.
    """
    git_bin = shutil.which("git") or "git"

    def git(*args: str) -> list[str]:
        out = subprocess.run(
            [git_bin, *args], cwd=root, capture_output=True, text=True, check=False
        ).stdout
        return out.split()

    base = git("merge-base", "HEAD", "@{upstream}") or ["HEAD"]
    return sorted(
        {
            *git("diff", "--name-only", base[0]),
            *git("ls-files", "--others", "--exclude-standard"),
        }
    )


def python_tests(root: Path) -> list[Path]:
    """All Python test files.

    Returns:
        The sorted paths.
    """
    return sorted((root / "tests").rglob("test_*.py"))


def ts_tests(root: Path) -> list[Path]:
    """All TS test files.

    Returns:
        The sorted paths.
    """
    return sorted((root / "tests" / "ts").rglob("*.test.ts"))


def _imports(path: Path) -> set[Path]:
    found = set()
    for match in IMPORT.finditer(path.read_text(encoding="utf-8", errors="ignore")):
        base = path.parent / (match.group(1) or match.group(2))
        for suffix in SUFFIXES:
            candidate = Path(str(base) + suffix).resolve()
            if candidate.is_file():
                found.add(candidate)
                break
    return found


def affected_ts(root: Path, changed: list[str]) -> list[str]:
    """TS tests whose import closure holds a changed file.

    Returns:
        The test paths, relative to the repo root.
    """
    changed_paths = {(root / name).resolve() for name in changed}
    selected = []
    for test in ts_tests(root):
        seen: set[Path] = set()
        todo = [test.resolve()]
        while todo:
            current = todo.pop()
            if current in seen:
                continue
            seen.add(current)
            todo.extend(_imports(current))
        if seen & changed_paths:
            selected.append(str(test.relative_to(root)))
    return selected


def _prompt_readers(root: Path, path: Path) -> set[str]:
    """Pick the tests for a changed prompt file.

    That is the size and lint checks, tests named for its kind or stem, and tests
    that quote its stem (or its folder for a generic stem) or its file name.

    Returns:
        The test paths, relative to the repo root.
    """
    parts = path.relative_to(PROMPTS).parts
    stem = path.parent.name if path.stem in GENERIC_STEMS else path.stem
    kinds = {part.rstrip("s") for part in parts[:-1] if part not in {"shared", "pi"}}
    quoted = rf"""(?:^|['"/\s]){re.escape(stem)}(?:\.md\b|['"/])"""
    named = re.compile(quoted, re.MULTILINE)
    picked = set()
    for test in python_tests(root):
        rel = str(test.relative_to(root))
        text = test.read_text(encoding="utf-8", errors="ignore")
        if (
            PROMPT_CHECKS.search(rel)
            or any(kind and kind in test.stem for kind in {*kinds, stem})
            or named.search(text)
        ):
            picked.add(rel)
    return picked


def affected_python(root: Path, changed: list[str]) -> list[str]:
    """Python tests that read a changed non-Python file. Testmon handles .py files.

    Returns:
        The test paths, relative to the repo root.
    """
    selected: set[str] = set()
    for name in changed:
        if name.endswith(".py") or not name.startswith("src/"):
            continue
        path = Path(name)
        if name.startswith(PROMPTS):
            selected.update(_prompt_readers(root, path))
            continue
        needle = re.compile(f"{re.escape(path.parent.name)}|{re.escape(path.name)}")
        selected.update(
            str(test.relative_to(root))
            for test in python_tests(root)
            if needle.search(test.read_text(encoding="utf-8", errors="ignore"))
        )
    return sorted(selected)


def runs_everything(changed: list[str]) -> bool:
    """Whether a changed file can affect any test.

    Returns:
        True when a shared file changed.
    """
    return any(name.startswith(RUN_EVERYTHING) for name in changed)


def touches(changed: list[str], kind: str) -> bool:
    """Whether the static checks for ``kind`` (py or ts) can be affected.

    Returns:
        True when a file of that kind or a shared file changed.
    """
    suffixes = (".py",) if kind == "py" else (".ts", ".js", ".mjs")
    return runs_everything(changed) or any(name.endswith(suffixes) for name in changed)


def select(root: Path, kind: str, changed: list[str]) -> list[str]:
    """The tests to run for ``kind`` (python or ts), or ``[ALL]``.

    Returns:
        The test paths, or ``["ALL"]``.
    """
    if runs_everything(changed):
        return [ALL]
    if kind == "ts":
        return affected_ts(root, changed)
    return affected_python(root, changed)


def main(argv: list[str]) -> int:
    """Print the selection for the kind in ``argv[1]``.

    Returns:
        The exit code.
    """
    root = Path(__file__).resolve().parents[2]
    if argv[1] == "has":
        sys.stdout.write("yes\n" if touches(changed_files(root), argv[2]) else "no\n")
        return 0
    picked = select(root, argv[1], changed_files(root))
    sys.stdout.write("\n".join(picked) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
