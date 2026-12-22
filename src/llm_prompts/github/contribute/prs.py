"""Open-PR lookup and tip checks."""

from __future__ import annotations

from collections.abc import Sequence
from functools import partial
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile

from ...git.network import raise_showing_stderr, with_retries
from ...guards.commit.gate_run import _run_fingerprint, _run_key
from ...guards.receipts import ReceiptStore
from .. import api as github_api
from ..state.pull_requests import PrState as PrState
from .body import open_pr, pr_body, pr_template
from .commands import _ask, _gh_installed, _gh_json, _gh_repo_name, _git
from .models import _CHECK_TAIL_LINES, _DEV_ENV_VARS, _JUSTFILES, _PR_URL_NUMBER, Commit


def _commit_of(repo: Path, sha: str) -> Commit:
    if (known := _ask(repo, lambda snapshot: snapshot.commit(sha))) is not None:
        return Commit(sha, known.subject, (), is_merge=len(known.parents) > 1)
    parents, _, subject = _git(
        "log", "--no-show-signature", "-1", "--format=:%P%x09%s", sha, repo=repo
    ).partition("\t")
    return Commit(sha, subject, (), is_merge=len(parents.split()) > 1)


def _pr_number_of(repo: Path, branch: str) -> int:
    """Return the number of the open PR whose head is ``branch``, through gh or the GitHub API."""
    if _gh_installed():
        login = _gh_json("api", "user", repo=repo)["login"]
        pulls = _gh_json(
            "api",
            "--paginate",
            "--slurp",
            f"repos/{_gh_repo_name(repo)}/pulls?state=open&per_page=100",
            repo=repo,
        )
        prs = [
            {"number": pull["number"], "headRefName": pull["head"]["ref"]}
            for page in pulls
            for pull in page
            if pull["user"]["login"] == login
        ]
    else:
        prs = with_retries(
            partial(
                github_api.pr_list,
                repo,
                f"is:open head:{branch}",
                ["number", "headRefName"],
            )
        )
    [pr] = [pr for pr in prs if pr["headRefName"] == branch]
    return int(pr["number"])


def _open_pr_number(repo: Path, branch: str) -> int | None:
    """Return the number of the open PR whose head is ``branch``, or None when it has none."""
    try:
        return _pr_number_of(repo, branch)
    except (subprocess.CalledProcessError, ValueError):
        return None


def _review_limit_block(repo: Path, branch: str) -> str | None:
    """Return why no new PR for ``branch`` may open while the user's open PRs in ``repo`` reach the review limit."""
    from ...guards.review_limit import (
        failure_note,
        limit_block,
        open_pr_count,
        reset_failures,
    )
    from ...guards.review_total import queue_block, total_block

    scope = "/".join(github_api.base_repo(repo))
    reset_failures()
    count = open_pr_count(str(repo), scope)
    block = (
        limit_block(scope, str(repo), count, brief=True) if count is not None else None
    ) or (
        total_block(scope, str(repo), brief=True)
        or queue_block(scope, str(repo), brief=True)
    )
    if not block and (note := failure_note()):
        print(f"warning: {note}", file=sys.stderr)
    return block if block and _open_pr_number(repo, branch) is None else None


def _review_block(repo: Path, branch: str) -> str | None:
    """Return why ``branch`` may not be pushed from a pi session while its diff has no clean review."""
    from ...guards.gate import guards_active
    from ...guards.push.review_block import review_block
    from ...guards.receipts import gate_label, reviewed, shell_session

    session = shell_session()
    unreviewed = guards_active() and not reviewed(repo, branch, session)
    return (
        review_block("the push", gate_label(repo), repo, branch, session)
        if unreviewed
        else None
    )


def _open_pr(
    repo: Path,
    base: str,
    branch: str,
    head_owner: str,
    title: str,
    commits: Sequence[Commit],
    depends_on: Sequence[str] = (),
    why: str = "",
    draft: bool = True,
    body: str = "",
    closes: Sequence[int] = (),
) -> tuple[int, bool]:
    """Open a PR for ``branch`` titled ``title`` with ``body``, else the built body, a draft unless ``draft`` is false, and return its number, or that of the existing one and True."""
    try:
        url = open_pr(
            repo,
            base,
            f"{head_owner}{branch}",
            title,
            body or pr_body(pr_template(repo, base), commits, depends_on, why, closes),
            draft,
        )
    except subprocess.CalledProcessError as error:
        if "already exists" not in (error.stderr or ""):
            raise_showing_stderr(error)
        return _pr_number_of(repo, branch), True
    return int(_PR_URL_NUMBER.search(url)[1]), False  # type: ignore[index]


def _check_commands(checkout: Path, base: str) -> list[list[str]]:
    """Return the commands CI runs on ``checkout``: the locked installs, ``just``, and ``just bench-diff BASE`` where the justfile has that recipe."""
    commands = []
    if (checkout / "uv.lock").exists():
        commands.append(["uv", "sync", "--locked"])
    if (checkout / "pnpm-lock.yaml").exists():
        commands.append(["pnpm", "install", "--frozen-lockfile"])
    commands.append(["just"])
    try:
        recipes = subprocess.run(
            ["just", "--summary"],
            cwd=checkout,
            capture_output=True,
            text=True,
            check=False,
        ).stdout.split()
    except OSError:
        recipes = []
    if "bench-diff" in recipes:
        commands.append(["just", "bench-diff", base])
    return commands


def check_tip(repo: Path, tip: str, base: str) -> str | None:
    """Run the repo's CI checks on a fresh clone of ``tip``, and return the first failing command with its output tail, or None.

    The clone sits apart from the repo's other checkouts, so a justfile finds no
    sibling checkout to install as editable. A tip with no justfile passes. A tip
    whose tree holds a fresh passing receipt for `just` skips that step, and the
    installs too where nothing else runs.
    """
    base_sha = _git("rev-parse", base, repo=repo)
    env = {k: v for k, v in os.environ.items() if k not in _DEV_ENV_VARS}
    with tempfile.TemporaryDirectory(prefix="contribute-check-") as scratch:
        checkout = Path(scratch) / repo.name
        _git(
            "clone",
            "--quiet",
            "--shared",
            "--no-checkout",
            ".",
            str(checkout),
            repo=repo,
        )
        _git("checkout", "--quiet", "--detach", tip, repo=checkout)
        if not any((checkout / name).exists() for name in _JUSTFILES):
            return None
        tested = ReceiptStore().fresh(
            repo,
            _run_fingerprint(checkout, tip),
            _run_key(repo, str(repo), ["just"]),
        )
        commands = _check_commands(checkout, base_sha)
        if tested and commands[-1] == ["just"]:
            return None
        for argv in commands:
            if tested and argv == ["just"]:
                continue
            if shutil.which(argv[0]) is None:
                return f"`{argv[0]}` is not installed. Install it to run the repo's checks."
            try:
                ran = subprocess.run(
                    argv,
                    cwd=checkout,
                    env=env,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    check=False,
                )
            except OSError as error:
                return f"`{shlex.join(argv)}` did not start ({error})"
            if ran.returncode != 0:
                tail = ran.stdout.splitlines()[-_CHECK_TAIL_LINES:]
                return "\n".join([f"`{shlex.join(argv)}` failed:", *tail])
    return None


_PR_STATE_FIELDS = (
    "state isDraft headRefOid title body headRefName reviewDecision isInMergeQueue"
)


def pr_states(repo: Path, numbers: Sequence[int]) -> dict[int, PrState]:
    """Fetch the state of PRs ``numbers`` with one GraphQL query."""
    owner, name = github_api.base_repo(repo)
    aliases = " ".join(
        f"pr{n}: pullRequest(number: {n}) {{ {_PR_STATE_FIELDS} }}" for n in numbers
    )
    query = (
        "query($owner: String!, $name: String!) "
        f"{{ repository(owner: $owner, name: $name) {{ {aliases} }} }}"
    )
    if _gh_installed():
        data = _gh_json(
            "api",
            "graphql",
            "-f",
            f"query={query}",
            "-f",
            f"owner={owner}",
            "-f",
            f"name={name}",
            repo=repo,
        )["data"]
    else:
        data = with_retries(
            partial(github_api.graphql, query, {"owner": owner, "name": name})
        )
    found = data["repository"]
    return {
        n: PrState(
            item["state"],
            item["isDraft"],
            item["headRefOid"],
            item["title"] or "",
            item["body"] or "",
            item["headRefName"],
            item["reviewDecision"] == "APPROVED",
            bool(item.get("isInMergeQueue")),
        )
        for n in numbers
        if (item := found.get(f"pr{n}")) is not None
    }
