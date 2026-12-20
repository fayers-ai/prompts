"""Live agent activity of an eagle-vision plan, from Claude Code run files."""

from __future__ import annotations

from contextlib import suppress
from datetime import UTC, datetime
import json
from operator import itemgetter
import os
from pathlib import Path
import re
import threading
import time
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable

WINDOW = 24 * 3600
LIVE = 900
TAIL_BYTES = 4 * 1024 * 1024
ENDS = {"user": False, "assistant": False, "cost-state": True}
Record = dict[str, Any]
_MATCH: dict[tuple[Path, str], tuple[int, str, str] | None] = {}
_TAIL: dict[Path, Record] = {}
_TAIL_LOCK = threading.Lock()


def _iso(seconds: float) -> str:
    """An ISO timestamp for epoch seconds."""
    return datetime.fromtimestamp(seconds, UTC).isoformat()


def _json(path: Path) -> Record:
    """The JSON object in a file, or {} for a missing or bad file."""
    with suppress(OSError, ValueError):
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    return {}


def _jsonl(path: Path) -> list[Record]:
    """The JSON objects of a file's lines, skipping bad lines and a missing file."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    items = []
    for line in text.splitlines():
        with suppress(ValueError):
            item = json.loads(line)
            if isinstance(item, dict):
                items.append(item)
    return items


def _first_prompt(path: Path) -> tuple[str, str] | None:
    """The prompt text and timestamp of a transcript's first line."""
    try:
        with path.open(encoding="utf-8", errors="replace") as handle:
            entry = json.loads(handle.readline())
    except (OSError, ValueError):
        return None
    message = entry.get("message") if isinstance(entry, dict) else None
    content = message.get("content") if isinstance(message, dict) else None
    if isinstance(content, list):
        content = " ".join(
            str(i.get("text", "")) for i in content if isinstance(i, dict)
        )
    if not isinstance(content, str):
        return None
    return content, str(entry.get("timestamp") or "")


def _run_match(journal: Path, base: Path) -> tuple[int, str, str] | None:
    """The (wave, stamp, start) of a run on the plan at base, else None."""
    key = (journal, str(base))
    if key in _MATCH:
        return _MATCH[key]
    first = next((e for e in _jsonl(journal) if e.get("type") == "started"), None)
    prompt = first and _first_prompt(
        journal.parent / f"agent-{first.get('agentId')}.jsonl"
    )
    if not prompt:
        return None
    text, start = prompt
    verdict = None
    for plan in (str(base.absolute()), str(base.resolve())):
        _, found, tail = text.partition(f"/tmp/eagle-vision{plan}/wave-")
        match = re.match(r"(\d+)/([A-Za-z0-9._-]+)/", tail) if found else None
        if match:
            verdict = (int(match[1]), match[2], start)
            break
    _MATCH[key] = verdict
    return verdict


def _detail(item: Record) -> str:
    """The name and short detail of a tool_use item."""
    name, args = item.get("name", ""), item.get("input") or item.get("arguments")
    args = args if isinstance(args, dict) else {}
    keys = {"Bash": "command", "Skill": "skill"}
    keys |= dict.fromkeys(("Read", "Edit", "Write"), "file_path")
    if name == "StructuredOutput":
        detail = "result"
    elif name in keys:
        detail = str(args.get(keys[name], ""))
    else:
        detail = next((v for v in args.values() if isinstance(v, str)), "")
    detail = " ".join(detail.split())[:160]
    return f"{name}: {detail}" if detail else str(name)


def _fresh() -> Record:
    return {
        "offset": 0,
        "tools": 0,
        "last": "",
        "started": "",
        "updated": "",
        "ended": False,
    }


def _tail(
    path: Path,
    kind: str = "tool_use",
    visit: Callable[[Record, Record, list[Record]], None] | None = None,
) -> Record:
    """Transcript facts, reading only the complete lines added since the last call.

    A first read of a big file starts TAIL_BYTES before its end, at a line start.
    Items of type kind are tool calls. visit(seen, entry, calls) sees each entry.
    """
    with _TAIL_LOCK:
        seen = _TAIL.setdefault(path, _fresh())
        try:
            size = path.stat().st_size
        except OSError:
            return seen
        if size < seen["offset"]:
            seen.clear()
            seen.update(_fresh())
        elif size == seen["offset"]:
            return seen
        start = seen["offset"] or max(0, size - TAIL_BYTES)
        try:
            with path.open("rb") as handle:
                handle.seek(start)
                data = handle.read()
        except OSError:
            return seen
        skip = (data.find(b"\n") + 1 or len(data)) if start != seen["offset"] else 0
        data = data[skip:]
        end = data.rfind(b"\n") + 1
        seen["offset"] = start + skip + end
        for raw in data[:end].splitlines():
            with suppress(ValueError):
                entry = json.loads(raw)
                if not isinstance(entry, dict):
                    continue
                seen["ended"] = ENDS.get(str(entry.get("type")), seen["ended"])
                stamp = entry.get("timestamp")
                if isinstance(stamp, str):
                    seen["started"] = seen["started"] or stamp
                    seen["updated"] = stamp
                message = entry.get("message")
                content = message.get("content") if isinstance(message, dict) else None
                items = content if isinstance(content, list) else []
                calls = [
                    i for i in items if isinstance(i, dict) and i.get("type") == kind
                ]
                for item in calls:
                    seen["tools"] += 1
                    seen["last"] = _detail(item)
                if visit:
                    visit(seen, entry, calls)
        return seen


def _summary(result: object) -> str:
    """One line for a journal result."""
    data = result if isinstance(result, dict) else {}
    if isinstance(data.get("lines"), list):
        text = " | ".join(map(str, data["lines"]))
    elif "status" in data:
        text = f"{data['status']}: {data.get('note', '')}"
        if data.get("files"):
            text += " files: " + ", ".join(map(str, data["files"]))
    else:
        text = json.dumps(result, separators=(",", ":"))
    return ("denied: " + text if data.get("denied") else text)[:300]


def _agent(
    run: Path, event: Record, results: Record, ended: bool, now: float
) -> Record:
    """The record of one agent of a run."""
    agent_id = str(event.get("agentId"))
    meta_file = run / f"agent-{agent_id}.meta.json"
    meta = _json(meta_file)
    transcript = run / f"agent-{agent_id}.jsonl"
    seen = _tail(transcript)
    label = str(event.get("label") or meta.get("description") or "")
    retry = label.endswith(":retry")
    role, _, target = (label[:-6] if retry else label).partition(":")
    try:
        fresh = now - transcript.stat().st_mtime < LIVE
    except OSError:
        fresh = False
    state = "stopped"
    if agent_id in results:
        state = "done"
    elif fresh and not ended:
        state = "running"
    with suppress(OSError):
        seen["started"] = seen["started"] or _iso(meta_file.stat().st_mtime)
    return {
        "label": label,
        "role": f"{role} retry" if retry else role,
        "node": None,
        "target": target,
        "type": meta.get("agentType", ""),
        "phase": event.get("phase") or meta.get("workflowPhase", ""),
        "state": state,
        "started": seen["started"],
        "updated": seen["updated"] or seen["started"],
        "tools": seen["tools"],
        "last": seen["last"],
        "result": _summary(results[agent_id]) if agent_id in results else "",
    }


def _run_agents(journal: Path, ended: bool, now: float) -> list[Record]:
    """The agent records of a run, newest first."""
    events = _jsonl(journal)
    results = {
        str(e.get("agentId")): e.get("result") for e in events if e["type"] == "result"
    }
    agents = {
        str(e.get("agentId")): _agent(journal.parent, e, results, ended, now)
        for e in events
        if e.get("type") == "started"
    }
    return sorted(agents.values(), key=itemgetter("started"), reverse=True)


def plan_activity(
    base: Path,
    node_ids: set[str],
    config_dir: Path | None = None,
    now: float | None = None,
) -> Record:
    """The agents of each recent workflow run on the plan at base, by run and node."""
    now = time.time() if now is None else now
    config = config_dir or Path(
        os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude"
    )
    runs: list[Record] = []
    nodes: dict[str, list[Record]] = {}
    journals: list[Path] = []
    with suppress(OSError):
        journals = list(config.glob("projects/*/*/subagents/workflows/*/journal.jsonl"))
    for journal in journals:
        with suppress(OSError):
            if now - journal.stat().st_mtime > WINDOW:
                continue
            match = _run_match(journal, base)
            if not match:
                continue
            run_file = journal.parents[3] / "workflows" / f"{journal.parent.name}.json"
            ended = run_file.exists()
            entry: Record = {
                "id": journal.parent.name,
                "wave": match[0],
                "stamp": match[1],
                "started": match[2] or _iso(journal.stat().st_mtime),
                "finished": ended,
                "status": _json(run_file).get("status"),
                "agents": [],
            }
            for record in _run_agents(journal, ended, now):
                if record["target"] in node_ids:
                    record["node"] = record["target"]
                    nodes.setdefault(record["target"], []).append(record)
                else:
                    entry["agents"].append(record)
            runs.append(entry)
    runs.sort(key=itemgetter("started"), reverse=True)
    return {
        "runs": runs,
        "nodes": {
            k: sorted(v, key=itemgetter("started"), reverse=True)[:20]
            for k, v in nodes.items()
        },
    }
