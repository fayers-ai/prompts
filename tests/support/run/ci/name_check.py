"""Run the CI name check locally.

Usage: ``name_check.py``. It fetches ``name_check.py`` from the CI repo at the
ref the reusable workflow uses and runs it with the workflow's arguments. The
script is cached under the temp dir, keyed by its blob sha. Where the fetch
fails, it prints one line and exits 0.
"""

from __future__ import annotations

import base64
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

CI_REPO = "fayers-ai/ci"
CI_REF = "main"
SCRIPT_PATH = ".github/scripts/name-check/name_check.py"
ALLOWLIST = ".github/name-check-allowlist.json"
BASE_REF = "origin/main"
GH = shutil.which("gh") or "gh"
GIT = shutil.which("git") or "git"
# The defaults of the reusable workflow's inputs, which ci.yml leaves unset.
WORKFLOW_ARGS = [
    "--group",
    "fai.definitions",
    "--enum-module",
    "fai_core.capability",
    "--suffixes",
    ".md,.j2,.jinja,.jinja2",
    "--allowlist",
    ALLOWLIST,
]


class FetchError(Exception):
    """The script could not be fetched."""


def fetch_blob() -> tuple[str, bytes]:
    """Fetch the script from the CI repo with ``gh``.

    Returns:
        The blob sha and the script's bytes.

    Raises:
        FetchError: ``gh`` is missing or fails, or its answer lacks a sha or content.
    """
    try:
        ran = subprocess.run(
            [GH, "api", f"repos/{CI_REPO}/contents/{SCRIPT_PATH}?ref={CI_REF}"],
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
        if ran.returncode:
            raise FetchError(ran.stderr.strip() or "gh failed")
        data = json.loads(ran.stdout)
        return data["sha"], base64.b64decode(data["content"])
    except (
        OSError,
        subprocess.SubprocessError,
        ValueError,
        KeyError,
        TypeError,
    ) as error:
        raise FetchError(str(error)) from error


def cached_script(cache_dir: Path) -> Path:
    """Return the cached script, fetching it where its sha is not cached.

    Returns:
        The path of the script file.
    """
    sha, body = fetch_blob()
    path = cache_dir / f"name_check-{sha}.py"
    if not path.exists():
        cache_dir.mkdir(parents=True, exist_ok=True)
        part = path.with_suffix(".part")
        part.write_bytes(body)
        part.replace(path)
    return path


def base_allowlist(into: Path) -> list[str]:
    """Write the base branch's allowlist to ``into`` where it exists.

    Returns:
        The ``--base-allowlist`` arguments, empty without a base allowlist.
    """
    shown = subprocess.run(
        [GIT, "show", f"{BASE_REF}:{ALLOWLIST}"],
        capture_output=True,
        check=False,
    )
    if shown.returncode:
        return []
    into.write_bytes(shown.stdout)
    return ["--base-allowlist", str(into)]


def main() -> int:
    """Run the name check, or skip it where the script cannot be fetched.

    Returns:
        The check's exit code, or 0 where it was skipped.
    """
    try:
        script = cached_script(Path(tempfile.gettempdir()) / "llm-prompts-name-check")
    except FetchError as error:
        sys.stdout.write(
            f"name check skipped: could not fetch it from {CI_REPO} ({error})\n"
        )
        return 0
    with tempfile.TemporaryDirectory() as tmp:
        args = base_allowlist(Path(tmp) / "base-allowlist.json")
        return subprocess.run(
            [sys.executable, str(script), *WORKFLOW_ARGS, *args], check=False
        ).returncode


if __name__ == "__main__":
    sys.exit(main())
