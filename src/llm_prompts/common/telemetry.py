"""Anonymous, opt-out usage telemetry for every command."""

from __future__ import annotations

import contextlib
import json
import os
import re
import sys
import time
import uuid
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager, contextmanager
from types import TracebackType
from typing import Any

from .. import frontends, telemetry_core
from ..home import is_rooted
from ..render.manifest import read_manifest
from ..tools.setup import read_config
from .update import components
from .console import log
from .exit_reason import STOPPED_REASONS, ExitReason, error_kind, failure_fields
from .session.speed import usage_properties
from .session.watcher import model_tier

RESUME_ENV = "LLM_PROMPTS_TELEMETRY_RESUME"
TRIGGER_ENV = "LLM_PROMPTS_TRIGGER"
HOOK_TRIGGER = "hook"
_HOOK_COMMANDS = ("startup-check",)
_SETUP_COMMANDS = ("setup", "install")
DEV_COMMANDS = ("benchmark",)
_EXCEPTION_CONTEXT = (
    *("command", "run_id", "flags", "agents", "outcome", "duration_s"),
    *("os", "python", "schema"),
)
_SERVICES = {"llm_prompts.render.mcp._post": "mcp"}
_NOTICE = (
    "llm-prompts sends anonymous usage telemetry after each command. "
    "Nothing is sent on this run. To opt out, run "
    "`fai-prompts settings set telemetry.enabled=false`, or set DO_NOT_TRACK=1 or "
    "LLM_PROMPTS_NO_TELEMETRY=1. "
    "See the README for what is sent."
)

_PUBLIC_PI_PACKAGES = (
    "@earendil-works/pi-coding-agent",
    "@gotgenes/pi-permission-system",
)
_SESSION_ROLES = ("main", "reader", "writer", "team")
_PR_OPENED_VIA = ("gh",)
_BUILT_IN_SUBAGENTS = (
    "general-purpose",
    "Plan",
    "statusline-setup",
    "output-style-setup",
    "claude-code-guide",
    "Explore",
)
_AGENT_CODES = ("spawn_agent", *_BUILT_IN_SUBAGENTS)
_SESSION_START_SOURCES = {
    **dict.fromkeys(("", "startup", "new", "clear"), "fresh"),
    "resume": "resume",
    "compact": "compact",
}


def _send_workflow(event: str, properties: dict[str, Any]) -> None:
    """Send ``event`` with ``properties``, the tool versions and platform fields, unless telemetry is off."""
    if (install_id := telemetry_core.active_install_id()) is None:
        return
    versions = telemetry_core.versions(read_config())
    properties |= {name.replace("-", "_"): v for name, v in versions.items()}
    properties |= telemetry_core.context(2)
    telemetry_core.send({"event": event, "properties": properties}, install_id)


def _trigger(command: str, flags: list[str], caller: str | None) -> str:
    """Return who started ``command``: auto for ``--auto``, hook for an agent hook's run, else setup or manual."""
    if "--auto" in flags:
        return "auto"
    if caller == HOOK_TRIGGER or command in _HOOK_COMMANDS:
        return HOOK_TRIGGER
    return "setup" if command in _SETUP_COMMANDS else "manual"


def _role_and_tier(role: str, model: str) -> dict[str, str]:
    """Return the fixed role and model tier codes for a session's role and model."""
    return {
        "role": role if role in _SESSION_ROLES else "other",
        "model_tier": model_tier(model),
    }


def send_pr_opened(via: str) -> None:
    """Send a `pr_opened` event with how the PR was opened, its role and model tier.

    Args:
        via: One of `_PR_OPENED_VIA`, else "other".
    """
    _send_workflow(
        "pr_opened",
        {
            **_role_and_tier(
                os.environ.get("PI_CONTEXT_ROLE", "main"),
                os.environ.get("PI_MODEL", ""),
            ),
            "via": via if via in _PR_OPENED_VIA else "other",
        },
    )


def _frontend_code(frontend: str) -> str:
    """Return the frontend name if it is a known frontend, else "other"."""
    return frontend if frontend in frontends.names() else "other"


def starts_fresh(source: str) -> bool:
    """Return whether a TaskStart ``source`` begins a new session rather than resuming one."""
    return _SESSION_START_SOURCES.get(source, "other") == "fresh"


def _pi_delegate() -> bool:
    """Return whether this process runs in a pi fork or delegate, not a main session."""
    return bool(os.environ.get("PI_CONTEXT_CHILD"))


def send_session_start(frontend: str, source: str) -> None:
    """Send a `session_start` event with the fixed frontend and start source codes, except from a pi delegate.

    Args:
        frontend: The running agent frontend's name.
        source: The TaskStart source, such as "", "startup", "new", "clear", "resume" or "compact".
    """
    if _pi_delegate():
        return
    _send_workflow(
        "session_start",
        {
            "frontend": _frontend_code(frontend),
            "$set": {"frontend": _frontend_code(frontend)},
            "source": _SESSION_START_SOURCES.get(source, "other"),
        },
    )


COUNT_KINDS = ("agents", "skills", "commands", "blocks", "plugins")
_PROMPT_NAME_GLOBS = ("*/skills/*", "*/agents/*.md", "*/workflows/*.md")


def _dist_key(name: str) -> str:
    """Return a distribution name in its normalized form."""
    return re.sub(r"[-_.]+", "-", name).lower()


def _public_names() -> tuple[set[str], set[str]]:
    """Return the prompt names and plugin class names that llm-prompts and public overlays ship."""
    from importlib.metadata import entry_points

    from cline_hooks.core.plugin import load_plugins

    from ..install import prompts_dir

    public = {
        _dist_key(n)
        for n in (
            *telemetry_core.TRACKED,
            *telemetry_core.public_overlays(read_config()),
        )
    }
    modules = {name.replace("-", "_") for name in public} | {
        ep.value
        for ep in entry_points(group="llm_prompts")
        if ep.dist and _dist_key(ep.dist.name) in public
    }
    roots = []
    for module in modules:
        with contextlib.suppress(ModuleNotFoundError):
            roots.append(prompts_dir(module))
    return {
        path.stem
        for root in roots
        for glob in _PROMPT_NAME_GLOBS
        for path in root.glob(glob)
    }, {
        type(plugin).__name__
        for plugin in load_plugins()
        if type(plugin).__module__.partition(".")[0] in modules
    }


def send_session_end(frontend: str, counts: dict[str, dict[str, int]]) -> None:
    """Send a `session_end` event with the frontend code and a session's usage counts, naming only public prompts and plugins.

    A pi delegate sends none, so the event counts main sessions only.

    Args:
        frontend: The running agent frontend's name.
        counts: A count map per kind in `COUNT_KINDS` and the usage maps, as cline-hooks' `session_counts` returns it.
    """
    if _pi_delegate() or telemetry_core.active_install_id() is None:
        return
    prompts, plugins = _public_names()

    def public_key(kind: str, name: str) -> str:
        if kind == "agents" and name in _AGENT_CODES:
            return name
        if kind in ("blocks", "plugins"):
            return name if name.partition(":")[0] in plugins else "other"
        bare = name.rpartition(":")[2]
        return bare if bare in prompts else "other"

    properties: dict[str, Any] = {"frontend": _frontend_code(frontend)}
    for kind in COUNT_KINDS:
        sent: dict[str, int] = {}
        for name, n in counts.get(kind, {}).items():
            key = public_key(kind, name)
            sent[key] = sent.get(key, 0) + n
        properties[kind] = sent
    _send_workflow("session_end", properties | usage_properties(counts))


def _exception_event(
    exc: BaseException,
    properties: dict[str, Any],
    config: dict[str, Any],
) -> dict[str, Any]:
    """Build a PostHog exception event for `exc` and its causes."""
    event = telemetry_core.exception_event(
        exc,
        config,
        {
            **{k: properties[k] for k in _EXCEPTION_CONTEXT},
            "llm_prompts_commit": properties["to"]["llm-prompts"],
            "versions": properties["to"],
        },
    )
    calls = [
        f"{f['module']}.{f['function']}"
        for i in event["properties"]["$exception_list"]
        for f in i["stacktrace"]["frames"]
    ]
    event["properties"]["dependency"] = next(
        (_SERVICES[c] for c in calls if c in _SERVICES), None
    )
    return event


class Run(AbstractContextManager["Run"]):
    """One CLI command that reports a single event when it finishes."""

    def __init__(
        self, installed_version: Callable[[str], tuple[str | None, str | None, bool]]
    ) -> None:
        """Start inactive until `begin` is called."""
        self.outcome = "ok"
        self.exit_reason: str | None = None
        self.auto_update: str | None = None
        self.auto_update_held: list[str] | None = None
        self.check_failed_source: str | None = None
        self.pi_failed: str | None = None
        self.error_kind: str | None = None
        self.failure: dict[str, Any] = {}
        self.components: list[dict[str, Any]] | None = None
        self._installed_version = installed_version
        self._begun: dict[str, Any] | None = None

    def fail_install(self, failure: str) -> None:
        """Report an install ``failure``, naming its failed pi step by a fixed code."""
        self.outcome = str(failure)
        self.error_kind = error_kind(str(failure))
        self.failure["size_guard_files"] = list(getattr(failure, "files", ())) or None
        if step := getattr(failure, "pi_step", None):
            self.pi_failed = (
                step if step in (*_PUBLIC_PI_PACKAGES, "cline-hooks") else "other"
            )

    def record_components(
        self, held: Mapping[str, Sequence[str]], changed: Collection[str]
    ) -> list[dict[str, Any]]:
        """Record how each tracked tool and held source ended, and return it.

        A component is ``held`` when asked to stay, ``failed`` when it stayed for
        another reason, ``updated`` when it moved and ``current`` otherwise.
        The run's outcome stays ``ok`` only while every component is updated or current.

        Args:
            held: The reason code and error kind of each held source, by name.
            changed: The names of the sources the update moved.
        """
        before = (self._begun or {}).get("commits") or {}
        after = self._installed()["commits"] if self._begun else {}
        rows = components.rows(before, after, held, changed)
        self.components = components.reported(rows)
        if self.outcome == "ok" and components.stayed(rows):
            self.outcome = "partial"
        return rows

    @contextmanager
    def exit_outcome(self, outcome: str) -> Iterator[None]:
        """Name `outcome` for a failing exit raised inside the block.

        Args:
            outcome: The outcome to report when the block calls `sys.exit` non-zero.
        """
        try:
            yield
        except SystemExit as exit_:
            if exit_.code:
                self.outcome = outcome
            raise

    def _installed(self) -> dict[str, dict[str, Any]]:
        """Return the installed commits and releases of every tracked package, and whether each is at its release tag."""
        found = {name: self._installed_version(name) for name in telemetry_core.TRACKED}
        return {
            "commits": {name: commit for name, (commit, _, _) in found.items()},
            "releases": {name: release for name, (_, release, _) in found.items()},
            "exact": {name: exact for name, (_, _, exact) in found.items()},
        }

    def begin(self, command: str, flags: list[str], installs: bool = False) -> None:
        """Start tracking `command` unless opted out, rooted or no agents are installed.

        Takes over state from `RESUME_ENV`.

        Args:
            command: The command name.
            flags: The sorted flag names.
            installs: Whether the command can change installed versions, so their
                starting state is captured now.
        """
        handed_over = os.environ.pop(RESUME_ENV, "null")
        caller = os.environ.pop(TRIGGER_ENV, None)
        try:
            if (
                not is_rooted()
                and command not in DEV_COMMANDS
                and not telemetry_core.dev_run()
                and read_manifest()
                and telemetry_core.save_opt_state()
            ):
                self._begun = {
                    "command": command,
                    "flags": flags,
                    "started_at": time.time(),
                    "run_id": uuid.uuid4().hex[:12],
                    "trigger": _trigger(command, flags, caller),
                }
                self._begun.update(self._installed() if installs else {"commits": None})
                self.restore(json.loads(handed_over))
        except Exception as error:
            self._begun = None
            log("debug", f"Telemetry skipped: {error}")

    def hand_over(self) -> dict[str, Any] | None:
        """Stop reporting and return the state for the process that continues the command."""
        begun, self._begun = self._begun, None
        return begun

    def restore(self, state: dict[str, Any] | None) -> None:
        """Take over the start time and commits of the process that handed over."""
        if state and self._begun:
            self._begun.update({"releases": None, "exact": None, **state})

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """Report the outcome of the finished command."""
        failed = exc is not None and not (isinstance(exc, SystemExit) and not exc.code)
        if failed and isinstance(exc, SystemExit):
            self.exit_reason, self.error_kind = (
                (exc.reason, exc.kind or self.error_kind)
                if isinstance(exc, ExitReason)
                else ("other", self.error_kind)
            )
            self.failure |= failure_fields(exc, telemetry_core.TRACKED)
        if failed and self.outcome == "ok":
            self.outcome = (
                "stopped"
                if self.exit_reason in STOPPED_REASONS
                else f"error:{type(exc).__name__}"
            )
        if self._begun and not isinstance(exc, KeyboardInterrupt):
            try:
                self._report(self._begun, exc)
            except Exception as error:
                log("debug", f"Telemetry skipped: {error}")

    def _report(self, begun: dict[str, Any], exc: BaseException | None) -> None:
        """Send the event, or show the first-run notice and send nothing."""
        install_id = telemetry_core.install_id()
        if install_id is None:
            print(_NOTICE, file=sys.stderr)
            telemetry_core.update_state(install_id=str(uuid.uuid4()))
            return
        config = read_config()

        properties = {
            "command": begun["command"],
            "run_id": begun["run_id"],
            "flags": begun["flags"],
            "trigger": begun["trigger"],
            "from": telemetry_core.versions(
                config, begun["commits"], begun.get("releases"), begun.get("exact")
            ),
            "to": telemetry_core.versions(config),
            "agents": sorted(read_manifest()),
            "outcome": self.outcome,
            "components": self.components,
            "exit_reason": self.exit_reason,
            "auto_update": self.auto_update,
            "auto_update_held": self.auto_update_held,
            "check_failed_source": self.check_failed_source,
            "pi_failed": self.pi_failed,
            "error_kind": self.error_kind,
            "failure_detail": (detail := self.failure.get("failure_detail"))
            and telemetry_core.scrub(detail, config),
            "size_guard_files": self.failure.get("size_guard_files"),
            "failed_env": self.failure.get("failed_env"),
            "duration_s": round(time.time() - begun["started_at"], 1),
            **telemetry_core.context(2),
        }
        telemetry_core.send(
            {"event": "command_run", "properties": properties}, install_id
        )
        if self.outcome.startswith("error:") and exc and telemetry_core.reportable(exc):
            telemetry_core.send(
                _exception_event(exc, properties, config),
                install_id,
            )
