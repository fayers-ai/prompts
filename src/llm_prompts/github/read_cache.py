"""Cache read-only GitHub queries on disk for a short time."""

from __future__ import annotations

import hashlib
import json
import os
import time
from typing import TYPE_CHECKING

from llm_prompts.tool_paths import tool_dir

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping


def cached_read(
    query: str,
    variables: Mapping[str, str | int],
    ttl: float,
    fetch: Callable[[], str | None],
    clock: Callable[[], float] = time.time,
) -> str | None:
    """Return the cached answer of a query, else fetch and store it.

    The key is the query and its variables. An answer older than ``ttl`` seconds
    is fetched again. A ``None`` answer is never stored.

    Returns:
        The answer text, or None where ``fetch`` returned None.
    """
    key = hashlib.sha256(
        json.dumps([query, dict(variables)], sort_keys=True).encode()
    ).hexdigest()
    path = tool_dir("llm-prompts", "cache") / "github-reads" / f"{key}.json"
    try:
        entry = json.loads(path.read_text(encoding="utf-8"))
        if clock() - entry["at"] < ttl:
            return str(entry["answer"])
    except (OSError, ValueError, KeyError, TypeError):
        pass
    answer = fetch()
    if answer is not None:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(f".{os.getpid()}.tmp")
            tmp.write_text(
                json.dumps({"at": clock(), "answer": answer}), encoding="utf-8"
            )
            tmp.replace(path)
        except OSError:
            pass
    return answer
