"""Constants and record types."""

from __future__ import annotations

from collections.abc import Callable, Iterable
import contextlib
from pathlib import Path
import re
import subprocess
from typing import NamedTuple

_DEPENDS_PREFIX = "Depends on "


WHAT_MARK = " [](#sync)"


_PR_SPEC = re.compile(r"[\w.-]+/[\w.-]+#\d+")


_WHAT_HEADING = re.compile(r"^## What\n", re.MULTILINE)


_DEPENDENCIES_HEADING = re.compile(r"^## Dependencies\n", re.MULTILINE)


_HEADING = re.compile(r"^## ", re.MULTILINE)


_SECTION_HEADING = re.compile(r"^##[ \t]+(.*?)[ \t]*$", re.MULTILINE)


_HTML_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)


_BLANK_LINES = re.compile(r"\n{3,}")


UNRECORDED_DAYS = 14


UNRECORDED_NAMES = 5


BACKUP_DAYS = 7


HELD_COMMITS = 30


LANDED_RULES_VERSION = 2


LANDED_RULES = f"{LANDED_RULES_VERSION}:{HELD_COMMITS}"


_PR_TEMPLATE_PATH = ".github/PULL_REQUEST_TEMPLATE.md"


_PR_TEMPLATE_DIRS = ("", ".github", "docs")


def _template_in(paths: Iterable[str]) -> str:
    """Return the PR template among ``paths`` as GitHub finds it (root, ``.github`` or ``docs``, any letter case), else the default path."""
    found = {path.lower(): path for path in paths}
    for directory in _PR_TEMPLATE_DIRS:
        name = f"{directory}/pull_request_template.md".lstrip("/")
        if name in found:
            return found[name]
    return _PR_TEMPLATE_PATH


def _listed_template(run: Callable[[list[str]], str], slug: str, query: str) -> str:
    """Return the PR template path of GitHub repo ``slug``, found by listing its template directories with ``run``."""
    listed: list[str] = []
    for directory in _PR_TEMPLATE_DIRS:
        with contextlib.suppress(subprocess.CalledProcessError):
            listed += run(
                [
                    "gh",
                    "api",
                    "--jq",
                    ".[].path",
                    f"repos/{slug}/contents/{directory}{query}",
                ]
            ).splitlines()
    return _template_in(listed)


_PR_LIMITS_PATH = ".github/pr-body.json"


_PR_CHECKER_PATH = ".github/scripts/pr-body.js"


PR_BODY_FILES = (_PR_TEMPLATE_PATH, _PR_LIMITS_PATH, _PR_CHECKER_PATH)


_SLUG_MAX_LEN = 50


_LEFTOVER_COMMENT = "leftover placeholder comment '<!--'"


_JUSTFILES = ("justfile", "Justfile", ".justfile")


_CHECK_TAIL_LINES = 40


_DEV_ENV_VARS = ("VIRTUAL_ENV", "UV_PROJECT_ENVIRONMENT")


class Commit(NamedTuple):
    """A single in-scope commit."""

    sha: str
    subject: str
    paths: tuple[str, ...]
    patch_id: str = ""
    authored_date: str = ""
    is_merge: bool = False


class Pr(NamedTuple):
    """A GitHub pull request associated with a branch."""

    number: int
    state: str
    url: str
    is_draft: bool = False


class OpenPr(NamedTuple):
    """An open GitHub pull request with its review state and commits."""

    pr: Pr
    branch: str
    review_decision: str
    commits: tuple[Commit, ...]
    body: str = ""
    head_sha: str = ""
    base_branch: str = ""
    title: str = ""
    auto_merge: bool = False


Target = tuple[str, Path, str]


Node = tuple[str, str]


_PR_URL_NUMBER = re.compile(r"/pull/(\d+)")
