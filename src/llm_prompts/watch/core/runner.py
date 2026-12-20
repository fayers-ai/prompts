"""Poll a source until a condition holds."""

from __future__ import annotations

import itertools
import json
import sys
import time
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor

from .condition import Condition, expand, parse
from .source import AuthError, Fields, Source, Stateful, WatchError
from .store import Persisted

EXIT_TIMEOUT = 124
MAX_CONSECUTIVE_FAILURES = 5
DISCOVERY = -1
MAX_WORKERS = 8


def _timeout_text(fields: Fields) -> str:
    inline = " ".join(f"{n}={v}" for n, v in fields.items() if "\n" not in v)
    blocks = [v for v in fields.values() if "\n" in v]
    return "\n".join([f"timeout ({inline})", *blocks])


def _describe(condition: Condition, current: Fields, baseline: Fields) -> str:
    value = current[condition.field]
    if condition.value is None and "," in value + baseline[condition.field]:
        old = set(baseline[condition.field].split(","))
        value = ",".join(i for i in value.split(",") if i not in old)
    if "\n" in value:
        return f"{condition.label}\n{value}"
    detail = f"{condition.field}={value}"
    if condition.label == detail:
        return detail
    return f"{condition.label} ({detail})"


def _report(
    source: Source, label: str, text: str, fields: Fields, as_json: bool
) -> None:
    if as_json:
        text = json.dumps(
            {"source": source.describe(), "condition": label, "fields": dict(fields)}
        )
    else:
        text = f"{source.describe()}: {text}"
    print(text, flush=True)


def _attempt[T](
    call: Callable[[], T],
    failures: list[Exception],
    streaks: dict[int, int],
    key: int,
    follow: bool,
) -> T | None:
    """Return the call's result, or None after a failure.

    The error goes to failures, except in follow mode while the call's consecutive
    failures stay under the limit, and never for a rejected token: then it is logged and retried on the next poll.
    """
    try:
        result = call()
    except Exception as error:
        streaks[key] = streaks.get(key, 0) + 1
        if (
            follow
            and not isinstance(error, AuthError)
            and streaks[key] < MAX_CONSECUTIVE_FAILURES
        ):
            print(f"watch: {error} Retrying.", file=sys.stderr)
        else:
            failures.append(error)
        return None
    streaks[key] = 0
    return result


def _fresh(
    conditions: list[Condition],
    terminals: list[Condition],
    fields: tuple[Fields, Fields],
    follow: bool,
    reported: set[Condition],
) -> tuple[list[Condition], list[Condition], set[Condition]]:
    """Return the matches to report, the terminal states hit and the level matches reported.

    With follow, every match not reported before, else only the first match.
    """
    baseline, current = fields
    matches = (c for c in conditions if c.matched(baseline, current))
    ended = [t for t in terminals if t.matched(current, current)]
    if not follow:
        return list(itertools.islice(matches, 1)), ended, reported
    matched = list(matches)
    fresh = [c for c in matched if c not in reported]
    return fresh, ended, {c for c in matched if c.level}


Discover = Callable[[], Sequence[Source]]


def _check_fields(conditions: list[Condition], current: Fields) -> None:
    for condition in conditions:
        if condition.field not in current:
            raise WatchError(
                f"Unknown field '{condition.field}'. Fields: {', '.join(current)}."
            )


def _unreported(
    source: Source, untils: list[str], ended: list[Condition]
) -> list[Condition]:
    """Return the terminal states not reported by an earlier run with the same arguments.

    The state hit now is remembered, so a restarted watch stays quiet about it.
    """
    if not ended or not isinstance(source, Persisted):
        return ended
    key = json.dumps(untils)
    done = source.reported(key)
    labels = {t.label for t in ended}
    source.remember(key, done | labels)
    return [t for t in ended if t.label not in done]


def _report_all(
    source: Source,
    fresh: list[Condition],
    ended: list[Condition],
    current: Fields,
    as_json: bool,
    baseline: Fields,
) -> None:
    shown = {c.field for c in fresh}
    for condition in fresh + [t for t in ended[:1] if t.field not in shown]:
        _report(
            source,
            condition.label,
            _describe(condition, current, baseline),
            current,
            as_json,
        )


def _raise_auth(failures: Sequence[Exception]) -> None:
    """Raise the first rejected-token failure, before anything is reported."""
    for failure in failures:
        if isinstance(failure, AuthError):
            raise failure


def _poll_all(
    sources: Sequence[Source],
    waiting: list[int],
    streaks: dict[int, int],
    follow: bool,
    failures: list[Exception],
) -> dict[int, Fields | None]:
    """Poll the waiting sources at once, so a round takes about one poll's time."""

    def one(index: int) -> tuple[Fields | None, list[Exception]]:
        errors: list[Exception] = []
        return _attempt(sources[index].poll, errors, streaks, index, follow), errors

    with ThreadPoolExecutor(MAX_WORKERS) as pool:
        done = dict(zip(waiting, pool.map(one, waiting), strict=True))
    for _, errors in done.values():
        failures.extend(errors)
    _raise_auth(failures)
    return {index: current for index, (current, _) in done.items()}


def _poll_until_done(
    initial: Sequence[Source],
    untils: list[str],
    interval: float | None,
    timeout: float | None,
    require_all: bool,
    follow: bool,
    discover: Discover | None = None,
    as_json: bool = False,
) -> int:
    sources: list[Source] = []
    terminals: list[list[Condition]] = []
    conditions: list[list[Condition]] = []

    def add(found: Sequence[Source]) -> list[int]:
        added = []
        for found_source in found:
            source = (
                Persisted(found_source)
                if isinstance(found_source, Stateful)
                else found_source
            )
            terminal = [parse(text, text) for text in getattr(source, "terminal", ())]
            added.append(len(sources))
            sources.append(source)
            terminals.append(terminal)
            conditions.append(
                expand(untils, source.aliases, getattr(found_source, "values", {}))
            )
        return added

    waiting = add(initial)
    stop = None if timeout is None else time.time() + timeout
    baselines: dict[int, Fields] = {}
    dead, streaks = set[int](), dict[int, int]()
    reported: dict[int, set[Condition]] = {}
    while True:
        round_start = time.time()
        currents, failures = dict[int, Fields](), list[Exception]()
        if discover:
            watched = {sources[index].describe() for index in waiting}
            found = _attempt(discover, failures, streaks, DISCOVERY, follow) or []
            waiting += add([s for s in found if s.describe() not in watched])
        polled = _poll_all(sources, waiting, streaks, follow, failures)
        for index in waiting[:]:
            current = polled[index]
            if current is None:
                continue
            currents[index] = current
            if index not in baselines:
                baselines[index] = current
                _check_fields(conditions[index] + terminals[index], current)
            fresh, ended, reported[index] = _fresh(
                conditions[index],
                terminals[index],
                (baselines[index], current),
                follow,
                reported.get(index, set()),
            )
            _report_all(
                sources[index],
                fresh,
                _unreported(sources[index], untils, ended) if follow else ended,
                current,
                as_json,
                baselines[index],
            )
            if ended or (fresh and not follow):
                waiting.remove(index)
            else:
                baselines[index] = current
            dead.update([index] if ended and not fresh and not follow else [])
            if (
                not follow
                and index not in waiting
                and (not require_all or index in dead)
            ):
                return 1 if index in dead else 0
        now = time.time()
        expired = stop is not None and now >= stop
        if expired:
            for index in [index for index in waiting if index in currents]:
                _report(
                    sources[index],
                    "timeout",
                    _timeout_text(currents[index]),
                    currents[index],
                    as_json,
                )
        if failures:
            raise failures[0]
        if not waiting and not discover:
            return 1 if dead else 0
        if expired:
            return EXIT_TIMEOUT
        every = sources[0].default_interval if interval is None else interval
        pause = max(0.0, every - (now - round_start))
        time.sleep(pause if stop is None else min(pause, stop - now))


def watch(
    sources: Sequence[Source],
    untils: list[str],
    *,
    interval: float | None,
    timeout: float | None,
    require_all: bool = False,
    follow: bool = False,
    discover: Discover | None = None,
    as_json: bool = False,
) -> int:
    """Poll until any source, or every source with require_all, matches, and return the exit code.

    With follow, print each match once per change, reset its baseline and keep polling until the timeout
    or a state in the source's optional ``terminal`` conditions.
    Without follow, a terminal state with no match in the same poll is printed and ends that source, and the exit code is 1 once no source can match.
    With discover, call it before each poll and add the sources it returns that are new, so the watch never ends on its own.
    With as_json, print each match and timeout as one JSON object with source, condition and fields.
    """
    try:
        return _poll_until_done(
            sources, untils, interval, timeout, require_all, follow, discover, as_json
        )
    except WatchError as error:
        print(f"watch: {error}", file=sys.stderr)
    except Exception as error:
        print(
            f"watch: unexpected error: {type(error).__name__}: {error}",
            file=sys.stderr,
        )
    return 1
