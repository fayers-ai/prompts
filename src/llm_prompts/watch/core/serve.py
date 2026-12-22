"""Serve many watches from one poll loop, driven by JSON lines."""

from __future__ import annotations

import argparse
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
import json
import queue
import sys
import threading
import time
from typing import Any

from .condition import Condition, expand, parse
from .runner import (
    MAX_CONSECUTIVE_FAILURES,
    MAX_WORKERS,
    _check_fields,
    _fresh,
    _unreported,
)
from .source import AuthError, Fields, Source, Stateful, WatchError
from .store import Persisted

DEFAULT_INTERVAL = 30.0
FOLLOW = True


class _Entry:
    """One watched source with its conditions and last fields."""

    def __init__(
        self,
        source: Source,
        conditions: list[Condition],
        untils: list[str],
        interval: float | None,
    ) -> None:
        self.source = source
        self.untils = untils
        self.interval = source.default_interval if interval is None else interval
        self.conditions = conditions
        self.terminals = [parse(t, t) for t in getattr(source, "terminal", ())]
        self.baseline: Fields | None = None
        self.reported: set[Condition] = set()
        self.failures = 0
        self.due = 0.0


Build = Callable[[str, Any], tuple[Sequence[Source], list[str]]]
Out = Callable[[str], object]


def _emit(out: Out, **event: object) -> None:
    out(json.dumps(event))


def _add(op: dict[str, Any], build: Build, interval: float | None) -> list[_Entry]:
    found, untils = build(op["source"], op.get("args"))
    entries = []
    for item in found:
        source = Persisted(item) if isinstance(item, Stateful) else item
        entries.append(
            _Entry(
                source,
                expand(untils, source.aliases, getattr(item, "values", {})),
                untils,
                interval,
            )
        )
    return entries


def _dispatch(
    op: dict[str, Any],
    entries: dict[str, list[_Entry]],
    build: Build,
    interval: float | None,
) -> None:
    kind = op["op"]
    if kind == "remove":
        entries.pop(op["id"], None)
    elif kind == "add":
        entries[op["id"]] = _add(op, build, interval)
    else:
        raise WatchError(f"Unknown op '{kind}'.")


def _apply(
    line: str,
    entries: dict[str, list[_Entry]],
    build: Build,
    out: Out,
    interval: float | None,
) -> None:
    ident = None
    try:
        op = json.loads(line)
        ident = op["id"]
        _dispatch(op, entries, build, interval)
    except KeyError as error:
        _emit(out, **({"id": ident} if ident else {}), error=error.args[0])
    except Exception as error:
        _emit(out, **({"id": ident} if ident else {}), error=str(error))


def _fetch(entry: _Entry) -> Fields | Exception:
    try:
        return entry.source.poll()
    except Exception as error:
        return error


def _handle(ident: str, entry: _Entry, result: Fields | Exception, out: Out) -> bool:
    """Report one poll result.

    Returns:
        True once the watch is over.
    """
    if isinstance(result, Exception):
        entry.failures += 1
        stop = (
            isinstance(result, AuthError) or entry.failures >= MAX_CONSECUTIVE_FAILURES
        )
        text = f"{result} Watch stopped." if stop else str(result)
        _emit(out, id=ident, error=text)
        return stop
    entry.failures = 0
    if entry.baseline is None:
        try:
            _check_fields(entry.conditions + entry.terminals, result)
        except WatchError as error:
            _emit(out, id=ident, error=f"{error} Watch stopped.")
            return True
    baseline = result if entry.baseline is None else entry.baseline
    fresh, ended, entry.reported = _fresh(
        entry.conditions, entry.terminals, (baseline, result), FOLLOW, entry.reported
    )
    entry.baseline = result
    shown = _unreported(entry.source, entry.untils, ended)
    for condition in fresh + shown:
        _emit(
            out,
            id=ident,
            source=entry.source.describe(),
            condition=condition.label,
            fields=dict(result),
        )
    return bool(ended)


def _poll_due(entries: dict[str, list[_Entry]], out: Out) -> None:
    now = time.monotonic()
    due = [(i, e) for i, group in entries.items() for e in group if e.due <= now]
    with ThreadPoolExecutor(MAX_WORKERS) as pool:
        results = list(pool.map(lambda pair: _fetch(pair[1]), due))
    for (ident, entry), result in zip(due, results, strict=True):
        entry.due = time.monotonic() + entry.interval
        if _handle(ident, entry, result, out):
            entries[ident].remove(entry)
    for ident in [i for i, group in entries.items() if not group]:
        del entries[ident]


def serve(
    read: Callable[[float], list[str] | None],
    build: Build,
    out: Out,
    *,
    interval: float | None = None,
) -> None:
    """Apply the lines read, poll the due entries and wait, until read gives None.

    read(wait) waits up to wait seconds for lines and returns them.
    """
    entries: dict[str, list[_Entry]] = {}
    while True:
        dues = [e.due for group in entries.values() for e in group]
        wait = max(0.0, min(dues) - time.monotonic()) if dues else DEFAULT_INTERVAL
        if (lines := read(wait)) is None:
            return
        for line in lines:
            _apply(line, entries, build, out, interval)
        _poll_due(entries, out)


def _stdin_reader() -> Callable[[float], list[str] | None]:
    """Return a reader of the stdin lines that arrived, or None once stdin closed."""
    lines: queue.Queue[str | None] = queue.Queue()

    def pump() -> None:
        for line in sys.stdin:
            if line.strip():
                lines.put(line)
        lines.put(None)

    threading.Thread(target=pump, daemon=True).start()

    def read(wait: float) -> list[str] | None:
        batch: list[str] = []
        try:
            item = lines.get(timeout=wait)
            while True:
                if item is None:
                    return None
                batch.append(item)
                item = lines.get_nowait()
        except queue.Empty:
            return batch

    return read


def build_source(
    name: str,
    args: Any,  # ruff: ignore[any-type]
) -> tuple[list[Source], list[str]]:
    """Build the sources of one added watch from argv-style args.

    Returns:
        The sources and the --until values in args.

    Raises:
        WatchError: The source is unknown or its args do not parse.
    """
    from .registry import sources

    source_type = sources().get(name)
    if source_type is None:
        raise WatchError(f"Unknown source '{name}'.")
    parser = argparse.ArgumentParser(exit_on_error=False)
    source_type.add_arguments(parser)
    parser.add_argument("--until", action="append", required=True)
    parser.set_defaults(follow=True, timeout=None, interval=None, all=False, json=False)
    try:
        parsed = parser.parse_args([str(a) for a in args or []])
        discoverer = getattr(source_type, "discoverer", None)
        if discoverer and discoverer(parsed):
            raise WatchError("serve does not support discovery (--author, --label).")
        built = source_type.from_args(parsed)
    except (argparse.ArgumentError, SystemExit) as error:
        raise WatchError(f"Bad args: {error}") from None
    found = list(built) if isinstance(built, Sequence) else [built]
    return found, parsed.until


def _print(text: str) -> None:
    print(text, flush=True)  # ruff: ignore[print]


def run(interval: float | None = None) -> int:
    """Serve stdin ops until stdin closes.

    Returns:
        The exit code.
    """
    serve(
        _stdin_reader(),
        build_source,
        _print,
        interval=interval,
    )
    return 0
