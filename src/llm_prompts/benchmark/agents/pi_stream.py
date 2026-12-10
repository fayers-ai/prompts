"""Read pi's streamed json output one line at a time."""

from __future__ import annotations

from llm_prompts.benchmark.runner.events import count, parse_line
from llm_prompts.benchmark.types import StartupPhase, Tokens

USAGE_KEYS = ("input", "output", "cacheRead", "cacheWrite")
_PHASES: dict[str, StartupPhase] = {
    "agent_start": "prompt_accepted",
    "message_update": "first_token",
}


def reply_usage(line: str) -> Tokens | None:
    """Return the usage of the model call that a streamed reply line ends, else None."""
    event = parse_line(line)
    message = event.get("message") if event else None
    if (
        event is None
        or event.get("type") != "message_end"
        or not isinstance(message, dict)
        or message.get("role") != "assistant"
    ):
        return None
    usage = message.get("usage")
    return Tokens(*(count(usage, key) for key in USAGE_KEYS))


def startup_phase(line: str) -> StartupPhase | None:
    """Return the startup phase a streamed output line ends, else None."""
    event = parse_line(line)
    return _PHASES.get(str(event.get("type"))) if event else None
