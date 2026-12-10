from collections.abc import Callable
import threading

import pytest

from llm_prompts.benchmark.runner.cache_gate import CacheGate
from llm_prompts.benchmark.types import Tokens

COLD = Tokens(input=10, cache_write=1000)
WARM = Tokens(input=10, cache_read=1000, cache_write=100)
Leave = Callable[[Tokens | None], None]


class Attempt:
    """A first turn that enters the gate on its own thread."""

    def __init__(self, gate: CacheGate) -> None:
        self.leave: Leave | None = None
        self._entered = threading.Event()
        threading.Thread(target=self._enter, args=(gate,), daemon=True).start()

    def _enter(self, gate: CacheGate) -> None:
        self.leave = gate.enter()
        self._entered.set()

    def started(self, wait_s: float = 1.0) -> bool:
        return self._entered.wait(wait_s)


def test_first_turns_run_one_at_a_time_until_a_turn_reads_a_warm_cache() -> None:
    gate = CacheGate()
    first, second = Attempt(gate), Attempt(gate)
    assert first.started()
    assert not second.started(0.1)
    assert first.leave
    first.leave(COLD)
    assert second.started()
    third = Attempt(gate)
    assert not third.started(0.1)
    assert second.leave
    second.leave(WARM)
    assert third.started()
    assert Attempt(gate).started()


def test_gate_opens_after_the_sequential_turn_limit() -> None:
    gate = CacheGate(max_sequential=2)
    for _ in range(2):
        attempt = Attempt(gate)
        assert attempt.started()
        assert attempt.leave
        attempt.leave(None)
    assert Attempt(gate).started()
    assert Attempt(gate).started()


@pytest.mark.parametrize(("elapsed_s", "opens"), [(599.0, False), (601.0, True)])
def test_gate_opens_once_the_timeout_after_the_first_turn_passes(
    elapsed_s: float, opens: bool
) -> None:
    now = [0.0]
    gate = CacheGate(timeout_s=600.0, clock=lambda: now[0])
    assert Attempt(gate).started()
    now[0] = elapsed_s
    assert Attempt(gate).started(0.1) is opens
