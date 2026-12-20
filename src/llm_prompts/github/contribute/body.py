"""PR title, body, template and check helpers."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from functools import partial
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from typing import NamedTuple

from ...common import telemetry
from ...common.exit_reason import ExitReason
from ...git.network import with_pr_create_retries, with_retries
from ...git.snapshot import resolve_ref
from ...git.worktrees import WorktreeEntry
from ...tools import repos
from .. import api as github_api
from ..pr_title import strip_issue_refs
from .commands import (
    _gh_installed,
    _gh_json,
    _git_at_sha,
    _git_cached,
    _refs,
    _run_with_retries,
    first_stderr_line,
)
from .models import (
    _BLANK_LINES,
    _DEPENDENCIES_HEADING,
    _DEPENDS_PREFIX,
    _HEADING,
    _HTML_COMMENT,
    _LEFTOVER_COMMENT,
    _PR_CHECKER_PATH,
    _PR_LIMITS_PATH,
    _PR_TEMPLATE_DIRS,
    _PR_TEMPLATE_PATH,
    _SECTION_HEADING,
    _WHAT_HEADING,
    WHAT_MARK,
    Commit,
    _template_in,
)


def push_remote(repo: Path, fork: bool = True) -> tuple[str, bool]:
    """Return the remote to push PR branches to and whether it is a fork, forking first (when ``fork``) if write access is lacking."""
    if _gh_installed():
        view = _gh_json("repo", "view", "--json", "viewerPermission", repo=repo)
        permission = view.get("viewerPermission")
    else:
        permission = with_retries(partial(github_api.viewer_permission, repo))
    if permission in ("WRITE", "MAINTAIN", "ADMIN"):
        return "origin", False
    if _gh_installed():
        if fork:
            _gh_json("repo", "fork", "--remote", repo=repo)
    elif not github_api.has_upstream(repo):
        owner, name = github_api.base_repo(repo)
        raise ExitReason(
            "no_push_access",
            f"No push access to {owner}/{name} and gh is not installed: fork it on GitHub, "
            "run `git remote rename origin upstream` and `git remote add origin <fork-url>`, "
            "then rerun.",
        )
    return "origin", True


def _wanted_title(entry: WorktreeEntry, commits: Sequence[Commit]) -> str:
    """Return the title ``entry``'s PR calls for: the recorded one, else one made from ``commits``."""
    return entry.title or pr_title(commits)


def pr_title(commits: Sequence[Commit]) -> str:
    """Return the first commit's subject, noting how many further commits the PR carries."""
    extra = len(commits) - 1
    return strip_issue_refs(commits[0].subject) + (f" (+{extra} more)" if extra else "")


def contribute_branch(login: str, branch: str) -> str:
    """Return the ``<login>/contribute/<branch>`` name a worktree branch is pushed under."""
    return f"{login}/contribute/{branch}"


def pr_template(repo: Path, base: str) -> str:
    """Return the PR template committed on ``base``."""
    return _base_reader(repo, base)(_PR_TEMPLATE_PATH)


def _what_lines(commits: Sequence[Commit]) -> list[str]:
    """Return the What section's subject bullets, one per non-merge commit, or per commit when all are merges."""
    shown = [commit for commit in commits if not commit.is_merge] or commits
    return [f"- {commit.subject}{WHAT_MARK}" for commit in shown]


def _with_depends(
    body: str, depends_on: Sequence[str], dropped: Sequence[str] = ()
) -> str:
    """Return ``body`` with the Depends on lines for ``depends_on`` in its Dependencies section, else at its end.

    Sync owns the lines ``Depends on <ref>`` for each ref in ``depends_on`` and
    ``dropped``. Dropped ones are removed and all other lines are kept.
    """
    written = {f"{_DEPENDS_PREFIX}{ref}" for ref in (*depends_on, *dropped)}
    if not written:
        return body
    kept = "\n".join(
        line for line in body.rstrip().split("\n") if line not in written
    ).rstrip()
    if not depends_on:
        return f"{kept}\n" if kept != body.rstrip() else body
    block = "\n".join(f"{_DEPENDS_PREFIX}{ref}" for ref in dict.fromkeys(depends_on))
    heading = _DEPENDENCIES_HEADING.search(f"{kept}\n")
    if heading is None:
        return f"{kept}\n\n{block}\n"
    text = f"{kept}\n"
    following = _HEADING.search(text, heading.end())
    end = following.start() if following else len(text)
    content = text[heading.end() : end].strip("\n")
    section = f"\n{content}\n{block}\n" if content else f"\n{block}\n"
    return text[: heading.end()] + section + (f"\n{text[end:]}" if following else "")


def _sections(markdown: str) -> dict[str, str]:
    """Return each ``## `` section's text without placeholder comments, by heading."""
    parts = _SECTION_HEADING.split(markdown)
    return {
        heading: _HTML_COMMENT.sub("", text).strip()
        for heading, text in zip(parts[1::2], parts[2::2])
    }


class PrBodyCheckError(Exception):
    """The PR body check could not run."""


def _missing_on_base(path: str) -> PrBodyCheckError:
    return PrBodyCheckError(f"base has no {path}, wait for the {repos.CI_REPO} sync PR")


class BodyReport(NamedTuple):
    """What the PR body checker found in a body."""

    unfilled: list[str]
    leftover_comment: bool

    @property
    def problems(self) -> list[str]:
        """Return what the PR template check rejects: a leftover ``<!--`` and each empty required section."""
        comment = [_LEFTOVER_COMMENT] if self.leftover_comment else []
        return comment + [f"section {heading} is empty" for heading in self.unfilled]


def check_pr_body(read: Callable[[str], str], template: str, body: str) -> BodyReport:
    """Run the repo's PR body checker, its files read by ``read``, on ``body`` against ``template``."""
    if shutil.which("node") is None:
        raise PrBodyCheckError("PR body check needs node on PATH")
    with tempfile.TemporaryDirectory() as root:
        for path in (_PR_LIMITS_PATH, _PR_CHECKER_PATH):
            target = Path(root, path)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(read(path), encoding="utf-8")
        try:
            result = subprocess.run(
                ["node", str(Path(root, _PR_CHECKER_PATH))],
                input=json.dumps({"template": template, "body": body}),
                capture_output=True,
                text=True,
                check=True,
            )
        except subprocess.CalledProcessError as error:
            reason = first_stderr_line(error)
            raise PrBodyCheckError(f"PR body check failed ({reason})") from error
    try:
        report = json.loads(result.stdout)
        return BodyReport(report["unfilled"], report["leftoverComment"])
    except (json.JSONDecodeError, KeyError) as error:
        raise PrBodyCheckError("PR body check failed (bad output)") from error


def _base_reader(repo: Path, base: str) -> Callable[[str], str]:
    """Return a reader of the files committed on ``base``."""

    def read(path: str) -> str:
        try:
            if sha := resolve_ref(_refs(repo), base):
                return _git_at_sha(repo, "show", f"{sha}:{path}")
            return _git_cached(repo, "show", f"{base}:{path}")
        except subprocess.CalledProcessError as error:
            if path == _PR_TEMPLATE_PATH:
                try:
                    listed = _git_cached(repo, "ls-tree", "-r", "--name-only", base)
                except subprocess.CalledProcessError:
                    raise _missing_on_base(path) from error
                if (found := _template_in(listed.splitlines())) != path:
                    return read(found)
            raise _missing_on_base(path) from error

    return read


def _checkout_or_base_reader(repo: Path) -> Callable[[str], str]:
    """Return a reader of ``repo``'s checked-out files that falls back to the base branch for one the checkout lacks."""

    def read(path: str) -> str:
        try:
            return (repo / path).read_text(encoding="utf-8")
        except FileNotFoundError:
            if path == _PR_TEMPLATE_PATH:
                local = (
                    str(file.relative_to(repo))
                    for directory in _PR_TEMPLATE_DIRS
                    for file in (repo / directory).glob("*")
                    if file.is_file()
                )
                if (found := _template_in(local)) != path:
                    return read(found)
            from .landed import base_ref

            try:
                base = base_ref(repo)
            except (subprocess.CalledProcessError, OSError) as error:
                raise _missing_on_base(path) from error
            return _base_reader(repo, base)(path)

    return read


def check_body(body_file: str | Path, repo: Path) -> int:
    """Print each problem in the PR body at ``body_file`` (stdin for ``-``) against ``repo``'s template and return 1 when there is one."""
    try:
        body = (
            sys.stdin.read()
            if body_file == "-"
            else Path(body_file).read_text(encoding="utf-8")
        )
    except OSError as error:
        print(f"PR body: {body_file}: {error.strerror}", file=sys.stderr)
        return 1
    try:
        read = _checkout_or_base_reader(repo)
        try:
            template = read(_PR_TEMPLATE_PATH)
        except PrBodyCheckError:
            print(f"PR body: no PR template in {repo}, nothing to check.")
            return 0
        problems = check_pr_body(read, template, body).problems
    except OSError as error:
        print(f"PR body: {error.filename}: {error.strerror}", file=sys.stderr)
        return 1
    except PrBodyCheckError as error:
        print(error, file=sys.stderr)
        return 1
    for problem in problems:
        print(f"PR body: {problem}", file=sys.stderr)
    return int(bool(problems))


def empty_sections_message(missing: Sequence[str], tool: str, branch: str) -> str:
    """Return a message naming the empty PR sections, with the sync flag for any that has one."""
    many = len(missing) > 1
    names = " and ".join([", ".join(missing[:-1]), missing[-1]] if many else missing)
    message = f"PR {'sections' if many else 'section'} {names} {'are' if many else 'is'} empty."
    if "Why" not in missing:
        return message
    return f'{message} Set Why with: fai-prompts contribute sync --tool {tool} --why {branch} "<why>"'


def _fill_section(body: str, heading: str, text: str) -> str:
    """Return ``body`` with ``text`` under ``heading`` when that section is missing or empty."""
    if not text or _sections(body).get(heading):
        return body
    match = re.search(rf"^##[ \t]+{re.escape(heading)}[ \t]*\n", body, re.MULTILINE)
    if match is None:
        return f"{body.rstrip()}\n\n## {heading}\n\n{text}\n"
    following = _HEADING.search(body, match.end())
    end = following.start() if following else len(body)
    rest = f"\n{body[end:]}" if following else ""
    return f"{body[: match.end()]}\n{text}\n{rest}"


def pr_body(
    template: str,
    commits: Sequence[Commit],
    depends_on: Sequence[str] = (),
    why: str = "",
    closes: Sequence[int | str] = (),
) -> str:
    """Return ``template`` without placeholder comments, with the What lines under its What heading, ``why`` under Why, Closes lines for ``closes`` under Issues and Depends on lines at the end."""
    lines = "\n".join(_what_lines(commits))
    template = _BLANK_LINES.sub("\n\n", _HTML_COMMENT.sub("", template))
    body, found = _WHAT_HEADING.subn(lambda m: f"{m[0]}\n{lines}\n", template, 1)
    return _with_depends(
        _fill_section(
            _fill_section(
                body if found else f"## What\n\n{lines}\n\n{template}", "Why", why
            ),
            "Issues",
            "\n".join(
                f"Closes #{ref}" if isinstance(ref, int) else f"Closes {ref}"
                for ref in closes
            ),
        ),
        depends_on,
    )


def rewrite_what(
    body: str,
    commits: Sequence[Commit],
    depends_on: Sequence[str] = (),
    dropped: Sequence[str] = (),
) -> str:
    """Return ``body`` with its What section's marked lines and trailing Depends on lines rebuilt, all else kept.

    A non-empty ``body`` without marked lines keeps its text apart from Depends on lines.
    """
    lines = _what_lines(commits)
    heading = _WHAT_HEADING.search(body)
    if heading is None:
        if body.strip():
            return _with_depends(body, depends_on, dropped)
        return _with_depends(
            "## What\n\n" + "\n".join(lines) + f"\n\n{body}", depends_on, dropped
        )
    following = _HEADING.search(body, heading.end())
    end = following.start() if following else len(body)
    section = body[heading.end() : end]
    if WHAT_MARK not in section:
        return _with_depends(body, depends_on, dropped)
    old = section.lstrip("\n").split("\n")
    stale = {f"{_DEPENDS_PREFIX}{ref}" for ref in (*depends_on, *dropped)}
    prose = "\n".join(
        line for line in old if line not in stale and not line.endswith(WHAT_MARK)
    ).strip("\n")
    trailing = section[len(section.rstrip("\n")) :]
    rebuilt = "\n" + "\n".join(lines) + (f"\n\n{prose}" if prose else "") + trailing
    return _with_depends(
        body[: heading.end()] + rebuilt + body[end:], depends_on, dropped
    )


def refreshed_pr(
    title: str,
    body: str,
    commits: Sequence[Commit],
    depends_on: Sequence[str] = (),
    dropped: Sequence[str] = (),
    new_title: str | None = None,
    why: str = "",
) -> tuple[str, str] | None:
    """Return the PR title and body ``commits`` call for, or None when both are already current.

    ``new_title`` replaces the title when given. ``why`` fills an empty Why section.
    """
    refreshed = (
        title if new_title is None else new_title,
        _fill_section(rewrite_what(body, commits, depends_on, dropped), "Why", why),
    )
    return None if refreshed == (title, body) else refreshed


def open_pr(
    repo: Path, base: str, head: str, title: str, body: str, draft: bool = True
) -> str:
    """Open a PR against ``base`` from ``head``, a draft unless ``draft`` is false, and return its URL."""
    branch = base.split("/", 1)[1]
    if _gh_installed():
        argv = ["gh", "pr", "create", *(["--draft"] if draft else []), "--base", branch]
        argv += ["--head", head, "--title", title, "--body", body]
        url = with_pr_create_retries(partial(_run_with_retries, argv, repo)).strip()
    else:
        url = with_pr_create_retries(
            partial(github_api.create_pr, repo, branch, head, title, body, draft)
        )
    telemetry.send_pr_opened(via="contribute")
    return url
