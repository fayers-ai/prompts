"""Read watched pull requests and issues in one GraphQL query, tracking changes."""

from __future__ import annotations

import hashlib
import json
import subprocess
import time
from typing import TYPE_CHECKING, Any, TypeVar, cast

from llm_prompts.github.api import graphql_partial
from llm_prompts.watch.sources.pr.reviews import open_threads

CHUNK = 50
ROUND_SECONDS = 2.0
GATE_SECONDS = 300
_NODE = (
    "__typename ... on PullRequest { number state isDraft merged updatedAt"
    " headRefOid headRefName title baseRefName reviewDecision mergeable"
    " mergeStateStatus autoMergeRequest { enabledAt }"
    " labels(first: 50) { nodes { name } }"
    " mergeQueueEntry { state position }"
    " comments { totalCount } reviews { totalCount }"
    " reviewThreads(first: 100) { nodes { isResolved"
    " comments(first: 1) { nodes { url } } } }"
    " commits(last: 1) { nodes { commit { statusCheckRollup { state"
    " contexts(first: 100) {"
    " nodes { __typename ... on CheckRun { name status conclusion }"
    " ... on StatusContext { context state } } } } } } } }"
)

if TYPE_CHECKING:
    from collections.abc import Callable

T = TypeVar("T")
Key = tuple[str, int]


def build_query(numbers: list[int]) -> str:
    """Return a query reading each number of one repository under its own alias."""
    aliases = " ".join(
        f"n{n}: issueOrPullRequest(number: {n}) {{ {_NODE} }}" for n in numbers
    )
    return (
        "query($owner: String!, $name: String!) {"
        f" repository(owner: $owner, name: $name) {{ {aliases} }} }}"
    )


def open_thread_urls(pull: dict[str, Any]) -> list[str]:
    """Return the first comment URL of each unresolved thread of a probed PR."""
    return [
        thread["comments"]["nodes"][0]["url"]
        for thread in pull["reviewThreads"]["nodes"]
        if not thread["isResolved"]
    ]


def _failed_aliases(errors: list[dict[str, Any]]) -> set[str] | None:
    """Return the aliases an error names, or None where an error names none."""
    aliases: set[str] = set()
    for error in errors:
        path = error.get("path") or []
        if len(path) < 2:  # ruff: ignore[magic-value-comparison]
            return None
        aliases.add(str(path[1]))
    return aliases


def time_dependent(result: object) -> bool:
    """Return whether a poll result holds fields that change with time alone."""
    if not isinstance(result, dict):
        return False
    return result.get("ci") in {"pending", "stuck"} or "true" in {
        result.get("auto_merge"),
        result.get("idle"),
    }


class Probe:
    """Batches the reads of watched items and gates each full poll on a digest."""

    def __init__(self, max_age: float = ROUND_SECONDS) -> None:
        """Reuse a read for max_age seconds, so the polls of one round share a query."""
        self._max_age = max_age
        self._watched: set[Key] = set()
        self._nodes: dict[Key, dict[str, Any] | None] = {}
        self._read_at: dict[Key, float] = {}
        self._seen: dict[tuple[Key, str], str] = {}
        self._open: set[Key] = set()
        self._last: dict[tuple[Key, str], tuple[float, object]] = {}

    def watch(self, slug: str, number: int) -> None:
        """Include the item in the next batched read."""
        self._watched.add((slug, number))

    def node(self, slug: str, number: int) -> dict[str, Any] | None:
        """Return the item's fields, or None where the probe could not read them."""
        key = (slug, number)
        if time.monotonic() - self._read_at.get(key, float("-inf")) > self._max_age:
            self._read(slug, key)
        return self._nodes.get(key)

    def _read(self, slug: str, wanted: Key) -> None:
        numbers = sorted({n for s, n in self._watched | {wanted} if s == slug})
        owner, name = slug.split("/", 1)
        for start in range(0, len(numbers), CHUNK):
            chunk = numbers[start : start + CHUNK]
            failed: set[str] | None = set()
            try:
                data, errors = graphql_partial(
                    build_query(chunk), {"owner": owner, "name": name}
                )
                found = data["repository"] or {}
                failed = _failed_aliases(errors)
            except (subprocess.CalledProcessError, KeyError, TypeError):
                found, failed = {}, None
            for n in chunk:
                bad = failed is None or f"n{n}" in failed
                self._nodes[slug, n] = found.get(f"n{n}")
                if bad:
                    self._drop_seen((slug, n))
                    self._open.add((slug, n))
                else:
                    self._open.discard((slug, n))
                self._read_at[slug, n] = time.monotonic()
                if (item := self._nodes[slug, n]) and item.get("state") != "OPEN":
                    self._watched.discard((slug, n))

    def _drop_seen(self, key: Key) -> None:
        for seen in [k for k in self._seen if k[0] == key]:
            del self._seen[seen]

    def changed(self, slug: str, number: int, variant: str = "") -> bool:
        """Return whether the item differs from the last read reported.

        An unread item always counts as changed.
        """
        key = (slug, number)
        item = self.node(slug, number)
        if item is None or key in self._open:
            self._drop_seen(key)
            return True
        digest = hashlib.sha256(json.dumps(item, sort_keys=True).encode()).hexdigest()
        if self._seen.get((key, variant)) == digest:
            return False
        self._seen[key, variant] = digest
        return True

    def open_threads(self, slug: str, number: int) -> list[str]:
        """Return a PR's unresolved thread URLs, read alone where the probe failed."""
        node = self.node(slug, number)
        if node and "reviewThreads" in node:
            return open_thread_urls(node)
        return open_threads(slug, number)[1]

    def gated(
        self, slug: str, number: int, poll: Callable[[], T], variant: str = ""
    ) -> T:
        """Return the last poll result while the item is unchanged, for a while."""
        key = (slug, number)
        slot = (key, variant)
        last = self._last.pop(slot, None)
        unchanged = not self.changed(slug, number, variant)
        if (
            unchanged
            and last
            and not time_dependent(last[1])
            and time.monotonic() - last[0] < GATE_SECONDS
        ):
            self._last[slot] = last
            return cast("T", last[1])
        result = poll()
        self._last[slot] = (time.monotonic(), result)
        return result


PROBE = Probe()
