from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from cline_hooks.core.parameters import WebResearchParameters
from cline_hooks.core.plugin import (
    HookResult,
    HooksPlugin,
    hookimpl,
    is_subagent,
    reset_on_lifecycle,
)
from cline_hooks.core.protocol import get_protocol
from cline_hooks.core.shared.research import (
    ResearchSpec as ResearchSpec,
    _ResearchState as _ResearchState,
    _store as _store,
    drain_research as drain_research,
    get_research as get_research,
    record_research as record_research,
    record_research_use as record_research_use,
    reset as reset,
)
from cline_hooks.core.vocabulary import (
    CanonicalHook,
    CanonicalTool,
)
from cline_hooks.frontends.kiro.protocol import KiroProtocol
from fai_core import FrontendCapability

from llm_prompts import frontends
from llm_prompts.guards.gate import session_frontend

if TYPE_CHECKING:
    from collections.abc import Callable

logger = logging.getLogger("hooks.ResearchPlugin")

RESEARCH_TRACE_CAP = 15

SUBAGENT_REPORT_SUFFIX = (
    " If your reply is a report or result, repeat it in FULL and append the sources line at the end - "
    "never reply with only the sources line."
)

DEFAULT_RESEARCH_TRACE_HEADER = "RESEARCH TRACE: MUST cite the lookups behind this turn's claims to the user, in ONE line only."

USER_SEES_HOOK_OUTPUT_RESEARCH_TRACE_HEADER = (
    "RESEARCH TRACE: MUST cite lookups behind this turn's claims, in ONE "
    "line only - the user already sees this hook's raw output."
)

# Keyed by the frontend's Protocol class; a frontend with no entry gets the default, which
# assumes nothing about where hook output surfaces.
RESEARCH_TRACE_HEADERS: dict[type | None, str] = {
    KiroProtocol: (
        "RESEARCH TRACE: MUST start your reply with a line break, then write ONE "
        "line in exactly this format, with no other text on that line: Sources: <tool> "
        '"<detail>", <tool> "<detail>", ... - substituting each tool/detail '
        "pair from the lookups below, copied verbatim, each detail written "
        "only once. No narration, no commentary, no parentheses, no restating "
        "a detail a second time."
    ),
}


def research_trace_header(*, subagent: bool = False) -> str:
    """Return the Stop research-trace instruction header for the live frontend.

    Args:
        subagent: Whether the Stop is a subagent's, whose reply is its report and
            so is told to repeat it in full.

    Returns:
        The frontend's header, or DEFAULT_RESEARCH_TRACE_HEADER where it
        declares none, with the report-repeat instruction for a subagent.
    """
    spec = get_protocol().frontend_spec
    frontend = frontends.load().get(session_frontend())
    if frontend is not None and frontend.has(FrontendCapability.USER_SEES_HOOK_OUTPUT):
        header = USER_SEES_HOOK_OUTPUT_RESEARCH_TRACE_HEADER
    else:
        header = RESEARCH_TRACE_HEADERS.get(
            spec.protocol if spec else None, DEFAULT_RESEARCH_TRACE_HEADER
        )
    return header + SUBAGENT_REPORT_SUFFIX if subagent else header


def format_research_trace(records: list[dict[str, str]], header: str) -> str:
    """Format recorded research lookups into a grouped, deduped, capped note.

    Detail lines are capped at RESEARCH_TRACE_CAP with a "(+N more)" note;
    tools whose lookups carried no detail still get a bare line, so their use
    is never silently dropped.

    Args:
        records: Research records in call order, each with "tool" and "detail", and
            "agent" when a subagent made the lookup.
        header: The protocol-specific instruction header to prepend.

    Returns:
        A RESEARCH TRACE note listing lookups grouped by tool and agent, or an empty
        string if there are no records.
    """
    if not records:
        return ""

    grouped: dict[str, list[str]] = {}
    for record in records:
        agent = record.get("agent")
        details = grouped.setdefault(
            f"{record['tool']} via {agent}" if agent else record["tool"], []
        )
        detail = record["detail"]
        if detail and detail not in details:
            details.append(detail)

    detail_lines: list[str] = []
    bare_lines: list[str] = []
    total_details = 0
    shown_details = 0
    for tool, details in grouped.items():
        if not details:
            bare_lines.append(f"- {tool}")
            continue
        total_details += len(details)
        room = RESEARCH_TRACE_CAP - shown_details
        if room <= 0:
            continue
        capped = details[:room]
        shown_details += len(capped)
        detail_lines.append(f"- {tool}: " + ", ".join(f'"{d}"' for d in capped))

    lines = [header, *detail_lines, *bare_lines]
    hidden = total_details - shown_details
    if hidden:
        lines.append(f"(+{hidden} more lookups not shown)")

    return "\n".join(lines)


class ResearchPlugin(HooksPlugin):
    """Supplies the default research tool set and emits the Stop research trace."""

    hookspecs = ResearchSpec

    @hookimpl
    def research_tools(self) -> dict[str, Callable[[dict[str, Any]], str]]:
        """Return the web lookup tools with their URL and query extractors.

        Returns:
            Mapping of web_fetch and web_search to their detail extractors.
        """
        return {
            CanonicalTool.WEB_FETCH: lambda parameters: (
                WebResearchParameters.build(parameters).fetch_detail
            ),
            CanonicalTool.WEB_SEARCH: lambda parameters: (
                WebResearchParameters.build(parameters).search_detail
            ),
        }

    def on_hook(
        self, hook_name: str, *, logger: logging.Logger, **kwargs: object
    ) -> HookResult | None:
        """Emit the grouped research-citation trace on Stop.

        Args:
            hook_name: The hook event name.
            logger: This plugin's hook-scoped child logger.
            **kwargs: Hook-specific keyword arguments.

        Returns:
            A HookResult carrying the trace note, or None if there is nothing
            to report.
        """
        if reset_on_lifecycle(
            hook_name,
            kwargs,
            reset,
            frozenset({CanonicalHook.TASK_START, CanonicalHook.TASK_COMPLETE}),
        ):
            return None
        if hook_name != CanonicalHook.STOP:
            return None
        task_id = kwargs.get("task_id")
        if not isinstance(task_id, str):
            return None
        subagent = is_subagent(kwargs)
        trace = format_research_trace(
            drain_research(task_id), research_trace_header(subagent=subagent)
        )
        if not trace:
            return None
        return (
            HookResult(notes=[trace]) if subagent else HookResult(passive_notes=[trace])
        )
