"""Planning status of an eagle-vision plan: what each node still lacks."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import suppress
import json
from operator import itemgetter
import os
from pathlib import Path
import re
import time
from typing import TYPE_CHECKING, Any

from live.activity import LIVE, WINDOW, Record, _iso, _json, _tail, plan_activity

if TYPE_CHECKING:
    from collections.abc import Iterable

Visit = Callable[[Record, Record, list[Record]], None]

SECTIONS = ("In", "Out", "Accept")


def node_status(
    sections: dict[str, str],
    front: tuple[str | None, str | None],
    stage: str,
    mtime: float,
    contract: bool = False,
) -> dict[str, Any]:
    """The sections, test and subject a todo node lacks, and its file's edit time.

    A contract node has nothing to plan, so it lacks nothing.
    """
    missing: list[str] = []
    if stage == "todo" and not contract:
        missing = [name for name in SECTIONS if not sections.get(name)]
        missing += [
            k for k, value in zip(("test", "subject"), front, strict=True) if not value
        ]
    return {"missing": missing, "edited": _iso(mtime)}


def plan_layer(
    sections: dict[str, str],
    order: list[str],
    children: list[dict[str, str]] | None = None,
) -> str | None:
    """The first empty PLAN.md section, the layer being planned, else None.

    Later is a free parking section, so it is never a layer.

    A plan with child plans keeps the sections from Graph on in its children, and
    the children name the layer once the parent's earlier sections are filled.
    """
    order = [n for n in order if n != "Later"]
    if not children:
        return next((n for n in order if sections and not sections.get(n)), None)
    built = order[order.index("Graph") :]
    own = plan_layer({**sections, **dict.fromkeys(built, "-")}, order)
    return own or next((n for c in children if (n := plan_layer(c, built))), None)


NODE_PATH = re.compile(
    r"([^\s\"'\\=:;&|()<>]+)/nodes/(?:(?:building|testing|done)/)?([A-Za-z0-9._-]+)\.md"
)
_ARG = r"\"[^\"]*\"|'[^']*'|[^\s\"']+"
FOCUS_CALL = re.compile(
    rf"focus\.py[\x22']?\s+([a-z-]+)\s+({_ARG})\s+({_ARG})(?:\s+({_ARG}))?"
)
WRITE_COMMANDS = {
    "set-test",
    "set-subject",
    "add",
    "link",
    "unlink",
    "rename",
    "reopen",
}
BATCH = 3
RESCAN = 600
_OLD: dict[Path, float] = {}


def _node_hits(
    text: str, name: str, roots: set[str], ids: set[str]
) -> list[tuple[str, bool]]:
    """The (node id, is a write) pairs that one tool call names."""

    def node(plan_dir: str, slug: str) -> str | None:
        parent, _, leaf = plan_dir.rstrip("/").rpartition("/")
        if plan_dir.rstrip("/") in roots:
            return slug if slug in ids else None
        found = f"{leaf}/{slug}"
        return found if found in ids and parent in roots else None

    writes = name.lower() in {"edit", "write"}
    hits = [(node(m[1], m[2]), writes) for m in NODE_PATH.finditer(text)]
    for call in FOCUS_CALL.finditer(text.replace('\\"', '"')):
        target = call[4] if call[1] == "rename" and call[4] else call[3]
        slug = re.sub(r"[^a-z0-9]+", "-", target.strip("\"'").lower()).strip("-")
        hits.append((node(call[2].strip("\"'"), slug), call[1] in WRITE_COMMANDS))
    return [(i, w) for i, w in hits if i]


def _visitor(roots: set[str], ids: set[str]) -> Visit:
    """A _tail visitor that records plan match, current node and touched nodes."""

    def visit(seen: Record, entry: Record, calls: list[Record]) -> None:
        message = entry.get("message")
        prompt = (
            message.get("content")
            if isinstance(message, dict) and message.get("role") == "user"
            else ""
        )
        texts = [json.dumps(prompt)] + [
            json.dumps(c.get("input") or c.get("arguments")) for c in calls
        ]
        seen["plan"] = seen.get("plan") or any(r in t for r in roots for t in texts)
        for call, text in zip(calls, texts[1:], strict=True):
            hits = _node_hits(text, str(call.get("name", "")), roots, ids)
            if len({i for i, _ in hits}) > BATCH:
                seen.update(node=None, scope="plan-wide")
                hits = []
            for node_id, write in hits:
                seen.update(node=node_id, scope="")
                touched = seen.setdefault("touched", [])
                if write and node_id not in touched:
                    touched.append(node_id)

    return visit


def _record(path: Path, seen: Record, now: float, **fields: str) -> Record:
    """The agent record of one matched transcript."""
    stamp = path.stat().st_mtime
    return {
        **fields,
        "state": "running" if now - stamp < LIVE and not seen["ended"] else "stopped",
        "started": seen["started"] or _iso(stamp),
        "updated": seen["updated"] or _iso(stamp),
        "tools": seen["tools"],
        "last": seen["last"],
        "node": seen.get("node"),
        "scope": seen.get("scope", ""),
        "touched": seen.get("touched", []),
    }


def _recent(paths: Iterable[Path], now: float) -> list[Path]:
    """The files of paths changed within WINDOW, not re-stat old ones for RESCAN."""
    found = []
    for path in paths:
        if now - _OLD.get(path, -RESCAN) < RESCAN:
            continue
        with suppress(OSError):
            if now - path.stat().st_mtime > WINDOW:
                _OLD[path] = now
            else:
                found.append(path)
    return found


def _claude_agents(config: Path, visit: Visit, now: float) -> list[Record]:
    """The matched lead and subagent transcripts of Claude Code sessions."""
    found: list[Record] = []
    for lead in _recent(config.glob("projects/*/*.jsonl"), now):
        seen = _tail(lead, "tool_use", visit)
        if seen.get("plan"):
            found.append(_record(lead, seen, now, name="lead", type=""))
        subagents = lead.with_suffix("").glob("subagents/agent-*.jsonl")
        for path in _recent(subagents, now):
            seen = _tail(path, "tool_use", visit)
            meta = _json(path.with_suffix(".meta.json"))
            if seen.get("plan"):
                name = meta.get("name") or meta.get("description") or path.stem
                kind = meta.get("customAgentType") or meta.get("agentType") or ""
                found.append(
                    _record(
                        path,
                        seen,
                        now,
                        name=str(name),
                        type=str(kind),
                    )
                )
    return found


def _pi_agents(pi: Path, visit: Visit, now: float) -> list[Record]:
    """The matched pi session transcripts, a fork named by file and typed by role."""
    found: list[Record] = []
    for path in _recent(pi.glob("sessions/*/*.jsonl"), now):
        seen = _tail(path, "toolCall", visit)
        if seen.get("plan"):
            with path.open(encoding="utf-8", errors="replace") as handle:
                first = json.loads(handle.readline() or "{}")
            role = (first.get("piContextForkInfo") or {}).get("role", "")
            name = path.stem if role else "lead"
            found.append(_record(path, seen, now, name=name, type=role))
    return found


def planning_activity(
    base: Path,
    node_ids: set[str],
    config_dir: Path | None = None,
    pi_dir: Path | None = None,
    now: float | None = None,
) -> Record:
    """The agents that work on the plan at base, from Claude Code and pi transcripts."""
    now = time.time() if now is None else now
    config = config_dir or Path(
        os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude"
    )
    pi = pi_dir or Path(
        os.environ.get("PI_CODING_AGENT_DIR") or Path.home() / ".pi" / "agent"
    )
    roots = {str(base.absolute()).rstrip("/"), str(base.resolve()).rstrip("/")}
    visit = _visitor(roots, node_ids)
    sources = [str(p) for p in (config / "projects", pi / "sessions") if p.is_dir()]
    agents = _claude_agents(config, visit, now) + _pi_agents(pi, visit, now)
    agents.sort(key=itemgetter("updated"), reverse=True)
    nodes: dict[str, list[Record]] = {}
    for agent in agents:
        for node_id in dict.fromkeys([agent["node"], *agent["touched"]]):
            if node_id:
                nodes.setdefault(node_id, []).append(agent)
    return {
        "sources": sources,
        "agents": agents,
        "nodes": {k: v[:20] for k, v in nodes.items()},
    }


def activity(base: Path, ids: set[str]) -> dict[str, Any]:
    """The run and planning agent activity on the plan."""
    return plan_activity(base, ids) | {"planning": planning_activity(base, ids)}
