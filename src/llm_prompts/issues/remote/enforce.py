"""The file-issue process that ``issue create`` runs itself.

The duplicate search is a GitHub API call and always runs. The taggers spend model
tokens, so they run only with ``--run-taggers``.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import re
import shutil
import subprocess
from urllib.parse import quote

from llm_prompts.github import api
from llm_prompts.issues import score

_SKILL = Path(__file__).parents[2] / "prompts/shared/skills/file-issue"
_TIMEOUT_S = 120
_STOP_WORDS = frozenset(
    [
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "for",
        "from",
        "in",
        "into",
        "is",
        "it",
        "of",
        "on",
        "or",
        "that",
        "the",
        "this",
        "to",
        "with",
        "add",
        "fix",
        "make",
        "use",
        "when",
        "not",
        "no",
    ]
)
_STATUSES = """
query($o: String!, $r: String!) {
  repository(owner: $o, name: $r) { planningStatuses(first: 20) { nodes { id name } } }
}
"""
_SET_STATUS = """
mutation($i: ID!, $s: ID!) {
  setIssueStatus(input: {issueId: $i, statusId: $s}) { issue { status { name } } }
}
"""
_NODE_ID = """
query($o: String!, $r: String!, $n: Int!) {
  repository(owner: $o, name: $r) { issue(number: $n) {
    id databaseId status { name }
  } }
}
"""


class TaggerError(Exception):
    """A tagger did not give a usable answer."""


@dataclass(frozen=True)
class Tags:
    """The tagger output: priority flags, est lines and effort flags."""

    flags: frozenset[str]
    lines: int | None
    effort_flags: frozenset[str]


def keywords(title: str) -> list[str]:
    """Return the distinctive words of ``title``.

    Returns:
        At most six words.
    """
    words = re.findall(r"[A-Za-z][\w-]{2,}", title.lower())
    return list(dict.fromkeys(w for w in words if w not in _STOP_WORDS))[:6]


def duplicates(repo: str, title: str) -> list[str]:
    """Return open and closed issues and PRs of ``repo`` that share title words.

    Returns:
        One ``#n title (state)`` line per match, or an empty list.
    """
    words = keywords(title)
    if not words:
        return []
    query = quote(f"repo:{repo} {' '.join(words)}")
    found = api.request("GET", f"/search/issues?q={query}&per_page=10")
    needed = min(2, len(words))
    hits = []
    for item in found.get("items", []):
        text = str(item["title"]).lower()
        if sum(word in text for word in words) >= needed:
            kind = "PR" if "pull_request" in item else "issue"
            hits.append(f"#{item['number']} {item['title']} ({kind}, {item['state']})")
    return hits


def _ask(prompt: str) -> str:
    from llm_prompts.benchmark.agents import AGENTS
    from llm_prompts.benchmark.agents.adapter import ModelNotSet
    from llm_prompts.benchmark.scenarios.checks.judge import judge_harness

    harness = judge_harness("auto")
    if not shutil.which(harness):
        raise TaggerError(
            "Neither pi nor claude is on PATH, so the taggers cannot run. "
            "Run the taggers yourself and pass the flags without --run-taggers."
        )
    agent = AGENTS[harness]
    try:
        model = str(agent.user_model)
    except ModelNotSet as error:
        raise TaggerError(str(error)) from error
    done = subprocess.run(
        [*agent.judge_argv("Answer exactly as the task says."), "--model", model],
        input=prompt,
        env=agent.judge_env(model, _TIMEOUT_S),
        capture_output=True,
        text=True,
        check=False,
        timeout=_TIMEOUT_S,
    )
    reply = agent.parse(((0.0, line) for line in done.stdout.splitlines()), 0.0)
    if done.returncode or reply.error:
        raise TaggerError(reply.error or done.stderr.strip()[:300] or "agent failed")
    return reply.final_text


def _json(text: str, opening: str) -> object:
    closing = "]" if opening == "[" else "}"
    start, end = text.find(opening), text.rfind(closing)
    if start < 0 or end < start:
        raise TaggerError(f"no JSON in the tagger reply: {text[:200]!r}")
    try:
        return json.loads(text[start : end + 1])
    except json.JSONDecodeError as error:
        raise TaggerError(f"bad JSON in the tagger reply: {error}") from error


def _filled(name: str, title: str, body: str) -> str:
    text = (_SKILL / name).read_text(encoding="utf-8")
    return text.replace("{title}", title).replace("{body}", body)


def run_taggers(title: str, body: str) -> Tags:
    """Run the priority and effort taggers on the smallest model.

    Returns:
        The tags they give.

    Raises:
        TaggerError: A tagger failed or gave an invalid answer.
    """
    flags = _json(_ask(_filled("priority-tagger.md", title, body)), "[")
    effort = _json(_ask(_filled("effort-tagger.md", title, body)), "{")
    if not isinstance(flags, list) or not set(flags) <= set(score.FLAG_NAMES):
        raise TaggerError(f"invalid priority flags: {flags!r}")
    if not isinstance(effort, dict):
        raise TaggerError(f"invalid effort answer: {effort!r}")
    efforts = effort.get("effort_flags") or []
    lines = effort.get("lines")
    if not isinstance(efforts, list) or not set(efforts) <= set(
        score.EFFORT_FLAG_NAMES
    ):
        raise TaggerError(f"invalid effort flags: {efforts!r}")
    if lines is not None and not isinstance(lines, int):
        raise TaggerError(f"invalid lines: {lines!r}")
    return Tags(frozenset(flags), lines, frozenset(efforts))


def finish(repo: str, number: int, parent: int | None) -> str | None:
    """Link a new issue to its parent and set a Status where none is set.

    Returns:
        The Status set, or None where a project workflow had set one.

    Raises:
        TaggerError: No Status is set and the repo has neither Backlog nor Todo.
    """
    owner, _, name = repo.partition("/")
    issue = api.graphql(_NODE_ID, {"o": owner, "r": name, "n": number})["repository"][
        "issue"
    ]
    status = None
    if not issue.get("status"):
        nodes = api.graphql(_STATUSES, {"o": owner, "r": name})["repository"][
            "planningStatuses"
        ]["nodes"]
        by_name = {node["name"]: node["id"] for node in nodes}
        status = next((s for s in ("Backlog", "Todo") if s in by_name), None)
        if status is None:
            raise TaggerError(f"{repo} has no Backlog or Todo status.")
        api.graphql(_SET_STATUS, {"i": issue["id"], "s": by_name[status]})
    if parent is not None:
        api.request(
            "POST",
            f"/repos/{repo}/issues/{parent}/sub_issues",
            {"sub_issue_id": issue["databaseId"]},
        )
    return status
