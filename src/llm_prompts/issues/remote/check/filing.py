"""Flag issues that lack the filing inputs a title and labels cannot show."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from llm_prompts.github import api

if TYPE_CHECKING:
    from llm_prompts.issues.remote.batch import Item

NEEDS_FILING = "needs-filing"
FILING_MARKER = "[LLM] <!-- needs-filing -->"
REQUIRED_SECTIONS = ("Problem", "Success criteria")


def _has_section(body: str, title: str) -> bool:
    """Return whether ``body`` has a heading ``title`` with text under it."""
    heading = re.search(
        rf"^#{{1,6}}\s+{re.escape(title)}\s*$", body, re.IGNORECASE | re.MULTILINE
    )
    if not heading:
        return False
    rest = body[heading.end() :]
    following = re.search(r"^#{1,6}\s", rest, re.MULTILINE)
    return bool((rest[: following.start()] if following else rest).strip())


def _missing(item: Item) -> list[str]:
    """Return the filing inputs the issue lacks: Status and the body sections."""
    found = [] if item.status() else ["Status"]
    body = item.node.get("body") or ""
    return found + [
        f"{title} section"
        for title in REQUIRED_SECTIONS
        if not _has_section(body, title)
    ]


def _filing_comment(missing: list[str]) -> str:
    if not missing:
        return f"{FILING_MARKER}\nThe filing inputs are complete."
    listed = "\n".join(f"- {name}" for name in missing)
    return f"{FILING_MARKER}\nThis issue is missing filing inputs:\n\n{listed}"


def flag(item: Item, labels: set[str]) -> None:
    """Keep the needs-filing label and one comment in step with the missing inputs."""
    missing = _missing(item)
    labelled = NEEDS_FILING in {x["name"] for x in item.node["labels"]["nodes"]}
    if not missing and not labelled:
        return
    base = f"/repos/{item.repo}/issues/{item.number}"
    if missing and not labelled:
        if NEEDS_FILING not in labels:
            api.request("POST", f"/repos/{item.repo}/labels", {"name": NEEDS_FILING})
            labels.add(NEEDS_FILING)
        api.request("POST", f"{base}/labels", {"labels": [NEEDS_FILING]})
    elif labelled and not missing:
        api.request("DELETE", f"{base}/labels/{NEEDS_FILING}")
    existing = next(
        (
            c
            for c in api.request("GET", f"{base}/comments?per_page=100") or []
            if FILING_MARKER in c["body"]
        ),
        None,
    )
    body = {"body": _filing_comment(missing)}
    if existing is None:
        api.request("POST", f"{base}/comments", body)
    elif existing["body"] != body["body"]:
        api.request(
            "PATCH", f"/repos/{item.repo}/issues/comments/{existing['id']}", body
        )
