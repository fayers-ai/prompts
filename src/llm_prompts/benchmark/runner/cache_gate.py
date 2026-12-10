"""Run first turns that share one agent setup one at a time until the cache is warm."""

from __future__ import annotations

from collections.abc import Callable
import threading
import time

from llm_prompts.benchmark.types import Tokens

MAX_SEQUENTIAL = 3
TIMEOUT_S = 600.0

Leave = Callable[[Tokens | None], None]


def warm(tokens: Tokens) -> bool:
    """Return whether a model call read the prompt from a warm cache."""
    prompt = tokens.input + tokens.cache_read + tokens.cache_write
    return tokens.cache_read > 0 and tokens.cache_write * 2 < prompt


def _stay_open(_tokens: Tokens | None) -> None:
    """Leave an open gate."""


class CacheGate:
    """Lets one first turn run at a time until a turn reads a warm cache.

    It also opens after ``max_sequential`` turns, or ``timeout_s`` after the first turn.
    """

    def __init__(
        self,
        max_sequential: int = MAX_SEQUENTIAL,
        timeout_s: float = TIMEOUT_S,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._max_sequential = max_sequential
        self._timeout_s = timeout_s
        self._clock = clock
        self._changed = threading.Condition()
        self._held = False
        self._open = False
        self._turns = 0
        self._deadline: float | None = None

    def enter(self) -> Leave:
        """Return the callback that ends this turn with its first call's usage."""
        with self._changed:
            if self._deadline is None:
                self._deadline = self._clock() + self._timeout_s
            while self._held and not self._open:
                remaining = self._deadline - self._clock()
                if remaining <= 0:
                    self._open = True
                else:
                    self._changed.wait(remaining)
            if self._open:
                return _stay_open
            self._held = True
            self._turns += 1
        return self._leave_once()

    def _leave_once(self) -> Leave:
        left = threading.Event()

        def leave(tokens: Tokens | None) -> None:
            with self._changed:
                if left.is_set():
                    return
                left.set()
                self._held = False
                if (tokens and warm(tokens)) or self._turns >= self._max_sequential:
                    self._open = True
                self._changed.notify_all()

        return leave

    def open(self) -> None:
        """Let every waiting and later turn run."""
        with self._changed:
            self._open = True
            self._changed.notify_all()
