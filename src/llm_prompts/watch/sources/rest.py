"""Conditional GitHub REST requests over HTTP, with the token read once from the gh CLI."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import time
from collections.abc import Mapping
from functools import cache
from http import HTTPStatus
from typing import Any, NamedTuple
from http.client import HTTPResponse
from urllib.parse import urlparse
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from ...git.network import run_with_retries
from ..core.source import AuthError, WatchError

PAGE = "?per_page=100"
GH_DEFAULT_REPO = "{owner}/{repo}"
BOOLEAN = ["true", "false"]
API_VERSION = "2022-11-28"
TIMEOUT_SECONDS = 30
ATTEMPTS = 3
RETRY_DELAY_SECONDS = 1.0
TRANSIENT_CODES = {502, 503, 504}
UTC_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def now(ago: float = 0) -> str:
    """Return the UTC time `ago` seconds back in GitHub's timestamp format."""
    return time.strftime(UTC_FORMAT, time.gmtime(time.time() - ago))


def utc_time(text: str) -> str:
    """Return text if it is a UTC time in GitHub's timestamp format."""
    try:
        time.strptime(text, UTC_FORMAT)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a UTC time: {text}") from None
    return text


def parse_target(text: str, kind: str = "PR", path: str = "pull") -> tuple[str, int]:
    """Parse a number, owner/repo#number or a URL whose number follows /path/."""
    match = re.fullmatch(
        rf"(?:https://github\.com/)?(?:([\w.-]+/[\w.-]+)(?:#|/{path}/))?(\d+)", text
    )
    if not match:
        raise argparse.ArgumentTypeError(f"invalid {kind} target '{text}'")
    return match.group(1) or GH_DEFAULT_REPO, int(match.group(2))


def resolve_bare(
    targets: list[tuple[str, int]], repos: list[str]
) -> list[tuple[str, int]]:
    """Put bare-number targets in the only --repo, refusing them with several."""
    if len(repos) > 1 and any(repo == GH_DEFAULT_REPO for repo, _ in targets):
        raise SystemExit("watch: with several --repo, give owner/repo#N.")
    bare = repos[0] if len(repos) == 1 else GH_DEFAULT_REPO
    return [(bare if repo == GH_DEFAULT_REPO else repo, n) for repo, n in targets]


class Response(NamedTuple):
    """A response's status code, lowercase header names and body."""

    code: int
    headers: dict[str, str]
    body: str


@cache
def token() -> str:
    """Return the GitHub token from GH_TOKEN, GITHUB_TOKEN or `gh auth token`, read once per process."""
    for name in ("GH_TOKEN", "GITHUB_TOKEN"):
        if value := os.environ.get(name):
            return value
    try:
        result = run_with_retries(
            ["gh", "auth", "token"], capture_output=True, text=True
        )
    except OSError:
        raise WatchError("gh is not installed.") from None
    except subprocess.CalledProcessError:
        raise AuthError("GitHub token rejected: gh is not logged in.") from None
    if result.returncode or not result.stdout.strip():
        raise AuthError("GitHub token rejected: gh is not logged in.")
    return result.stdout.strip()


def _url(path: str) -> str:
    host = os.environ.get("GH_HOST", "github.com")
    base = (
        "https://api.github.com" if host == "github.com" else f"https://{host}/api/v3"
    )
    if path.startswith(("https://", "http://")):
        if urlparse(path).netloc != urlparse(base).netloc:
            raise WatchError("GitHub returned a link to another host.")
        return path
    return f"{base}/{path}"


def _response(reply: HTTPError | HTTPResponse, code: int) -> Response:
    headers = {name.lower(): value for name, value in reply.headers.items()}
    body = "" if code == HTTPStatus.NOT_MODIFIED else reply.read().decode()
    return Response(code, headers, body)


def conditional_get(path: str, etag: str | None) -> Response:
    """GET path in this process, asking for a 304 when etag still matches."""
    request = Request(  # ruff: ignore[suspicious-url-open-usage]
        _url(path),
        headers={
            "Authorization": f"Bearer {token()}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": API_VERSION,
            **({"If-None-Match": etag} if etag else {}),
        },
    )
    last = "unknown error"
    for attempt in range(1, ATTEMPTS + 1):
        try:
            with urlopen(request, timeout=TIMEOUT_SECONDS) as reply:  # ruff: ignore[suspicious-url-open-usage]
                return _response(reply, reply.status)
        except HTTPError as error:
            if error.code not in TRANSIENT_CODES:
                return _response(error, error.code)
            last = f"HTTP {error.code}"
        except URLError as error:
            last = str(error.reason)
        except TimeoutError:
            last = "timed out"
        if attempt < ATTEMPTS:
            time.sleep(RETRY_DELAY_SECONDS * attempt)
    raise WatchError(f"GitHub is unreachable ({last}).")


def _message(body: str) -> str:
    """Return the message in a GitHub error body, or an empty string."""
    try:
        message = json.loads(body).get("message", "")
    except (ValueError, AttributeError):
        return ""
    return message if isinstance(message, str) else ""


class CachedRest:
    """Conditional GETs whose ETags, bodies and next-page links a watch stores between runs."""

    def __init__(self) -> None:
        """Start with an empty cache."""
        self._cache: dict[str, tuple[str, Any, str | None]] = {}
        self._used: set[str] = set()
        self._missing: set[str] = set()

    def describe(self) -> str:
        """Return the short label printed with the result."""
        raise NotImplementedError

    def load_state(self, state: Mapping[str, Any]) -> None:
        """Restore the cached responses a previous run stored."""
        self._cache = {
            path: (etag, data, link) for path, (etag, data, link) in state.items()
        }

    def dump_state(self) -> dict[str, Any]:
        """Return the cached responses this run used."""
        return {path: self._cache[path] for path in self._used if path in self._cache}

    def _get(self, path: str, optional: bool = False) -> tuple[Any, str | None]:
        self._used.add(path)
        if path in self._missing:
            return None, None
        cached = self._cache.get(path)
        response = conditional_get(path, cached[0] if cached else None)
        if response.code == HTTPStatus.NOT_MODIFIED and cached:
            return cached[1], cached[2]
        if response.code == HTTPStatus.NOT_FOUND and optional:
            self._missing.add(path)
            return None, None
        if response.code == HTTPStatus.UNAUTHORIZED:
            raise AuthError(
                f"GitHub token rejected: HTTP 401 {_message(response.body)} for {self.describe()}."
            )
        if response.code != HTTPStatus.OK:
            raise WatchError(
                f"GitHub request failed for {self.describe()}{f' (HTTP {response.code})' if response.code else ''}."
            )
        data = json.loads(response.body)
        link = re.search(r'<([^>]+)>;\s*rel="next"', response.headers.get("link", ""))
        following = link[1] if link else None
        self._cache[path] = (response.headers["etag"], data, following)
        return data, following

    def _get_all(self, path: str, key: str | None = None) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        next_path: str | None = path
        while next_path:
            data, next_path = self._get(next_path)
            items += data[key] if key else data
        return items

    def _cached_all(self, path: str) -> list[dict[str, Any]] | None:
        """Every cached page from path on, or None where one is not cached."""
        items: list[dict[str, Any]] = []
        next_path: str | None = path
        while next_path:
            if next_path not in self._cache:
                return None
            self._used.add(next_path)
            _, data, next_path = self._cache[next_path]
            items += data
        return items

    def _comments(self, path: str, count: int) -> list[dict[str, Any]]:
        """The comments at path, requested only when count differs from the cached list."""
        if not count:
            return []
        # shortcut: a deleted comment and a new one in one poll gap go unseen, compare ids if that matters.
        cached = self._cached_all(path)
        return (
            cached
            if cached is not None and len(cached) == count
            else self._get_all(path)
        )
