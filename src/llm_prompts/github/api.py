"""Minimal GitHub API client, used by ``contribute`` when the gh CLI is not installed or lacks a field."""

from __future__ import annotations

from datetime import UTC, datetime
import json
import os
import re
import subprocess
import sys
from collections.abc import Collection, Mapping, Sequence
from functools import cache, partial
from http import HTTPStatus
from pathlib import Path
from typing import Any, cast
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from ..common.exit_reason import ExitReason
from ..git.network import retry_rate_limit, run_with_retries

_CREDENTIAL_QUERY = "protocol=https\nhost=github.com\n\n"
_REMOTE_REPO = re.compile(
    r"^(?:git\+)?(?:[a-z+]+://)?(?:[^/@]+@)?([^/:@]+)[/:]([^/:]+)/([^/:@#?]+?)(?:\.git)?/?(?:[@#?].*)?$"
)
_API_URL = "https://api.github.com"
_API_VERSION = "2022-11-28"
_REQUEST_TIMEOUT_SECONDS = 30
_MAX_LISTED_PRS = 1000
_PAGE_SIZE = 100
_COMMITS_SELECTION = "commits(first: 250) { nodes { commit { oid messageHeadline messageBody authoredDate } } }"
_HELPER = "the git credential helper"
_REJECTED_ADVICE = {
    "GH_TOKEN": "Replace it, or unset it to use another source.",
    "GITHUB_TOKEN": "Replace it, or unset it to use another source.",
    _HELPER: "Refresh the stored credential, or run `gh auth login`.",
}
_NO_TOKEN_MESSAGE = (
    "contribute needs the GitHub CLI or a token: install gh and run `gh auth login`, "
    "or set GH_TOKEN to a token with pull request read/write access."
)


@cache
def token() -> str:
    """Return a GitHub token from GH_TOKEN, GITHUB_TOKEN, or the git credential helper."""
    for name in ("GH_TOKEN", "GITHUB_TOKEN"):
        if value := os.environ.get(name):
            return value
    completed = subprocess.run(
        ["git", "credential", "fill"],
        input=_CREDENTIAL_QUERY,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
        capture_output=True,
        text=True,
        check=False,
    )
    for line in completed.stdout.splitlines():
        if line.startswith("password=") and len(line) > len("password="):
            return line.removeprefix("password=")
    raise ExitReason("no_github_token", _NO_TOKEN_MESSAGE)


def token_source() -> str:
    """Return the name of where ``token()`` found its token."""
    for name in ("GH_TOKEN", "GITHUB_TOKEN"):
        if os.environ.get(name):
            return name
    return _HELPER


def has_upstream(repo: Path) -> bool:
    """Return whether ``repo`` has an ``upstream`` remote."""
    return _remote_url(repo, "upstream") is not None


def _remote_url(repo: Path, remote: str) -> str | None:
    completed = subprocess.run(
        ["git", "-C", str(repo), "remote", "get-url", remote],
        capture_output=True,
        text=True,
        check=False,
    )
    return completed.stdout.strip() if completed.returncode == 0 else None


def parse_remote(url: str) -> tuple[str, str, str] | None:
    """Return the (host, owner, name) of a git remote or tool source URL, or None when it names no repo."""
    match = _REMOTE_REPO.match(url)
    return match.groups() if match else None  # type: ignore[return-value]


def base_remote_url(repo: Path) -> str:
    """Return the URL of ``repo``'s upstream remote, else origin, else ""."""
    return _remote_url(repo, "upstream") or _remote_url(repo, "origin") or ""


@cache
def base_repo(repo: Path) -> tuple[str, str]:
    """Return the (owner, name) of ``repo``'s upstream remote, else origin."""
    parsed = parse_remote(base_remote_url(repo))
    if parsed is None:
        raise ExitReason(
            "no_github_remote",
            f"Cannot find the GitHub repository of {repo} from its remotes.",
        )
    return parsed[1], parsed[2]


@cache
def _canonical_repo(repo: Path) -> tuple[str, str]:
    """Return the current owner and name of ``repo``'s base repository.

    GitHub redirects a GET for a moved repository, but not a POST, a PATCH or a search.
    """
    owner, name = base_repo(repo)
    full_name = str(request("GET", f"/repos/{owner}/{name}")["full_name"])
    new_owner, _, new_name = full_name.partition("/")
    return new_owner, new_name


def request(method: str, path: str, payload: Any = None) -> Any:
    """Call the GitHub REST (or GraphQL) API and return the decoded JSON response, waiting out a rate limit."""
    return retry_rate_limit(lambda: _request(method, path, payload))


def _request(method: str, path: str, payload: Any = None) -> Any:
    api_request = Request(
        f"{_API_URL}{path}",
        data=None if payload is None else json.dumps(payload).encode(),
        method=method,
        headers={
            "Authorization": f"Bearer {token()}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": _API_VERSION,
        },
    )
    try:
        with urlopen(api_request, timeout=_REQUEST_TIMEOUT_SECONDS) as response:
            return json.loads(response.read() or b"null")
    except HTTPError as error:
        if error.code == HTTPStatus.UNAUTHORIZED:
            source = token_source()
            raise ExitReason(
                "bad_github_token",
                f"GitHub rejected the token from {source}. {_REJECTED_ADVICE[source]}",
            ) from error
        body = json.loads(error.read() or b"{}")
        details = [e["message"] for e in body.get("errors", []) if "message" in e]
        message = ": ".join([body.get("message", error.reason), *details])
        raise subprocess.CalledProcessError(
            1, [method, path], stderr=f"HTTP {error.code}: {message}"
        ) from error
    except URLError as error:
        raise subprocess.CalledProcessError(
            1, [method, path], stderr=f"failed to connect: {error.reason}"
        ) from error


def graphql(query: str, variables: dict[str, Any]) -> Any:
    """Run a GraphQL query and return its ``data``, waiting out a rate limit. A mutation is sent once."""
    if query.lstrip().startswith("mutation"):
        return _graphql(query, variables)
    return retry_rate_limit(lambda: _graphql(query, variables))


def graphql_partial(
    query: str, variables: dict[str, Any]
) -> tuple[Any, list[dict[str, Any]]]:
    """Run a read query and return its ``data`` with its ``errors``, keeping data that came back beside errors."""
    return cast(
        "tuple[Any, list[dict[str, Any]]]",
        retry_rate_limit(lambda: _graphql(query, variables, partial=True)),
    )


def _graphql(query: str, variables: dict[str, Any], *, partial: bool = False) -> Any:
    response = _request("POST", "/graphql", {"query": query, "variables": variables})
    if partial and response.get("data") and response.get("errors"):
        return response["data"], response["errors"]
    if response.get("errors"):
        message = str(response["errors"][0]["message"])
        if "rate limit" in message.lower():
            message += _reset_note()
        raise subprocess.CalledProcessError(
            1, ["POST", "/graphql"], stderr=f"GraphQL: {message}"
        )
    return (response["data"], []) if partial else response["data"]


def _reset_note() -> str:
    """Return a sentence saying when the hourly limit resets, or that a secondary limit applies."""
    try:
        graphql_limit = _request("GET", "/rate_limit")["resources"]["graphql"]
        reset = graphql_limit["reset"]
    except (subprocess.CalledProcessError, KeyError, TypeError):
        return ""
    if graphql_limit.get("remaining"):
        return " This is a secondary limit. Retry in a minute."
    return (
        f" The limit resets at {datetime.fromtimestamp(reset, UTC):%Y-%m-%dT%H:%M:%SZ}."
    )


@cache
def login() -> str:
    """Return the authenticated user's login."""
    return str(graphql("query { viewer { login } }", {})["viewer"]["login"])


_FIELD_SELECTIONS = {
    "commits": _COMMITS_SELECTION,
    "autoMergeRequest": "autoMergeRequest { enabledAt }",
    "mergeQueueEntry": "mergeQueueEntry { id }",
}


def _selection(fields: Sequence[str]) -> str:
    return " ".join(_FIELD_SELECTIONS.get(field, field) for field in fields)


def _gh_graphql(
    repo: Path, query: str, variables: dict[str, Any], *, check: bool = True
) -> Any:
    """Run a GraphQL query through ``gh api graphql`` and return its ``data``, or None when it fails and ``check`` is False."""
    argv = ["gh", "api", "graphql", "-f", f"query={query}"]
    for key, value in variables.items():
        flag = "-F" if isinstance(value, int) else "-f"
        argv += [] if value is None else [flag, f"{key}={value}"]
    ran = run_with_retries(argv, cwd=repo, capture_output=True, text=True, check=check)
    return None if ran.returncode else json.loads(ran.stdout)["data"]


def dequeue_before_relabel(
    repo: Path,
    owner: str,
    name: str,
    number: int,
    fields: Mapping[str, str],
    stale: Collection[str],
) -> None:
    """Remove PR ``number`` of ``owner/name`` from the merge queue if it is queued with any ``stale`` label.

    ``fields`` are the PR's watch fields, whose ``auto_merge`` is also true while it is queued.
    """
    if fields["auto_merge"] != "true" or not set(stale) & set(
        fields["labels"].split(",")
    ):
        return
    pull = _gh_graphql(
        repo,
        "query($owner: String!, $name: String!, $number: Int!) "
        "{ repository(owner: $owner, name: $name) "
        "{ pullRequest(number: $number) { id isInMergeQueue } } }",
        {"owner": owner, "name": name, "number": number},
    )["repository"]["pullRequest"]
    if pull["isInMergeQueue"]:
        _gh_graphql(
            repo,
            "mutation($id: ID!) { dequeuePullRequest(input: {id: $id}) { clientMutationId } }",
            {"id": pull["id"]},
        )


def merge_state(repo: Path, owner: str, name: str, number: int) -> str | None:
    """Say whether PR ``number`` of ``owner/name`` merged, sits in the merge queue or has auto-merge on, else None, also when the read fails."""
    data = _gh_graphql(
        repo,
        "query($owner: String!, $name: String!, $number: Int!) "
        "{ repository(owner: $owner, name: $name) "
        "{ pullRequest(number: $number) { merged isInMergeQueue autoMergeRequest { enabledAt } } } }",
        {"owner": owner, "name": name, "number": number},
        check=False,
    )
    if data is None:
        return None
    pull = data["repository"]["pullRequest"]
    if pull["merged"]:
        return "merged"
    if pull["isInMergeQueue"]:
        return "in the merge queue"
    return "auto-merge on" if pull["autoMergeRequest"] else None


def pr_list(
    repo: Path, qualifier: str, fields: Sequence[str], gh_repo: str | None = None
) -> list[dict[str, Any]]:
    """List the authenticated user's PRs in ``repo`` matching the search ``qualifier``.

    With ``gh_repo`` (``owner/name``) the search runs through gh instead of the API token.
    """
    if gh_repo is None:
        owner, name = _canonical_repo(repo)
        scope, run = f"repo:{owner}/{name} is:pr author:{login()}", graphql
    else:
        scope, run = f"repo:{gh_repo} is:pr author:@me", partial(_gh_graphql, repo)
    query = (
        "query($q: String!, $cursor: String) { search(query: $q, type: ISSUE, "
        f"first: {_PAGE_SIZE}, after: $cursor) {{ pageInfo {{ hasNextPage endCursor }} "
        f"nodes {{ ... on PullRequest {{ {_selection(fields)} }} }} }} }}"
    )
    variables: dict[str, Any] = {
        "q": f"{scope} {qualifier}".rstrip(),
        "cursor": None,
    }
    prs: list[dict[str, Any]] = []
    while len(prs) < _MAX_LISTED_PRS:
        search = run(query, variables)["search"]
        prs.extend(search["nodes"])
        if not search["pageInfo"]["hasNextPage"]:
            break
        variables["cursor"] = search["pageInfo"]["endCursor"]
    return prs


def queued_numbers(repo: Path, gh_repo: str) -> frozenset[int]:
    """Return the user's open PRs in ``gh_repo`` that are in the merge queue, where GitHub clears autoMergeRequest.

    The search runs through gh, as gh pr list has no merge queue field. A failed search warns and returns no PRs.
    """
    try:
        nodes = pr_list(repo, "is:open", ["number", "mergeQueueEntry"], gh_repo)
        return frozenset(
            node["number"] for node in nodes if node.get("mergeQueueEntry")
        )
    except (
        subprocess.CalledProcessError,
        json.JSONDecodeError,
        KeyError,
        TypeError,
    ) as error:
        print(f"warning: merge queue search failed: {error}", file=sys.stderr)
        return frozenset()


def pr_view(repo: Path, number: int, fields: Sequence[str]) -> dict[str, Any]:
    """Return ``fields`` of PR ``number``, with commits flattened to a list."""
    owner, name = _canonical_repo(repo)
    query = (
        "query($owner: String!, $name: String!, $number: Int!) { "
        "repository(owner: $owner, name: $name) { "
        f"pullRequest(number: $number) {{ {_selection(fields)} }} }} }}"
    )
    view: dict[str, Any] = graphql(
        query, {"owner": owner, "name": name, "number": number}
    )["repository"]["pullRequest"]
    if "commits" in view:
        view["commits"] = [node["commit"] for node in view["commits"]["nodes"]]
    return view


def viewer_permission(repo: Path) -> str:
    """Return the authenticated user's permission level on ``repo``."""
    owner, name = _canonical_repo(repo)
    query = (
        "query($owner: String!, $name: String!) { "
        "repository(owner: $owner, name: $name) { viewerPermission } }"
    )
    return str(
        graphql(query, {"owner": owner, "name": name})["repository"]["viewerPermission"]
    )


def create_pr(
    repo: Path, base: str, head: str, title: str, body: str, draft: bool = True
) -> str:
    """Open a PR, a draft unless ``draft`` is false, and return its URL."""
    owner, name = _canonical_repo(repo)
    payload = {"base": base, "head": head, "title": title, "body": body, "draft": draft}
    return str(request("POST", f"/repos/{owner}/{name}/pulls", payload)["html_url"])


def edit_pr(repo: Path, number: int, title: str, body: str) -> None:
    """Replace the title and body of PR ``number``."""
    owner, name = _canonical_repo(repo)
    payload = {"title": title, "body": body}
    request("PATCH", f"/repos/{owner}/{name}/pulls/{number}", payload)


def add_label(repo: Path, number: int, label: str) -> None:
    """Add ``label`` to PR ``number``."""
    owner, name = _canonical_repo(repo)
    request(
        "POST", f"/repos/{owner}/{name}/issues/{number}/labels", {"labels": [label]}
    )


def mark_ready(repo: Path, number: int) -> None:
    """Mark draft PR ``number`` ready for review."""
    mutation = (
        "mutation($id: ID!) { markPullRequestReadyForReview(input: "
        "{pullRequestId: $id}) { pullRequest { number } } }"
    )
    graphql(mutation, {"id": pr_view(repo, number, ["id"])["id"]})


def update_pr_branch(repo: Path, number: int) -> None:
    """Rebase PR ``number``'s branch onto its base."""
    mutation = (
        "mutation($id: ID!) { updatePullRequestBranch(input: "
        "{pullRequestId: $id, updateMethod: REBASE}) { pullRequest { number } } }"
    )
    graphql(mutation, {"id": pr_view(repo, number, ["id"])["id"]})
