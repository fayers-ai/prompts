"""The ``issue`` command: create and score issues."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import subprocess
import sys
from typing import TYPE_CHECKING

from llm_prompts import names, telemetry_core
from llm_prompts.config.settings import configured_list
from llm_prompts.github import api
from llm_prompts.issues import discover, fields, score
from llm_prompts.issues.remote import batch, enforce
from llm_prompts.issues.remote.plan import dates_only
from llm_prompts.tools.repos import OWNER, is_fai_repo

if TYPE_CHECKING:
    import argparse

OWN_REPOS = "work.own_repos"
KINDS = frozenset(flag.name for flag in score.KINDS)


def _flags(args: argparse.Namespace) -> frozenset[str] | None:
    if args.no_flags:
        return frozenset()
    return frozenset(args.flag) if args.flag else None


def _effort_flags(args: argparse.Namespace) -> frozenset[str] | None:
    if args.no_effort_flags:
        return frozenset()
    return frozenset(args.effort_flag) if args.effort_flag else None


def _summary(result: score.Score) -> str:
    return f"score={result.value:.1f} band={result.band}"


def _check_duplicates(args: argparse.Namespace) -> None:
    if args.checked_duplicates:
        return
    hits = enforce.duplicates(args.repo, args.title)
    if hits:
        print("Possible duplicates or parents:")
        print("\n".join(f"  {hit}" for hit in hits))
        raise ValueError("check them, then pass --checked-duplicates to file anyway.")


def _describe(flags: frozenset[str], lines: int | None, efforts: frozenset[str]) -> str:
    return f"flags={sorted(flags)} lines={lines} effort_flags={sorted(efforts)}"


_HOW_TO_TAG = (
    "Run the taggers yourself on a cheap model with minimal context, for example a "
    "Haiku cold worker or `claude -p --model haiku`. Give each only its prompt, "
    "`priority-tagger.md` and `effort-tagger.md` from the file-issue skill, plus the "
    "title and body. Then pass `--flag` or `--no-flags`, `--effort-flag` or "
    "`--no-effort-flags`, and `--lines`. "
    "To let this command run them, add `--run-taggers`."
)


def _tags(args: argparse.Namespace, body: str) -> enforce.Tags:
    given_flags, given_efforts = _flags(args), _effort_flags(args)
    overridden = (
        given_flags is not None or given_efforts is not None or args.lines is not None
    )
    if not args.run_taggers:
        if given_flags is None or given_efforts is None:
            raise ValueError(f"No tagger flags given. {_HOW_TO_TAG}")
        return enforce.Tags(given_flags, args.lines, given_efforts)
    tagged = enforce.run_taggers(args.title, body)
    print(f"tagger: {_describe(tagged.flags, tagged.lines, tagged.effort_flags)}")
    if not overridden:
        return tagged
    if not args.override_reason:
        raise ValueError("Flags you give override the taggers: add --override-reason.")
    result = enforce.Tags(
        tagged.flags if given_flags is None else given_flags,
        tagged.lines if args.lines is None else args.lines,
        tagged.effort_flags if given_efforts is None else given_efforts,
    )
    print(f"override: {_describe(result.flags, result.lines, result.effort_flags)}")
    print(f"override reason: {args.override_reason}")
    return result


def _create(args: argparse.Namespace) -> None:
    if not is_fai_repo(args.repo):
        raise ValueError(
            f"{args.repo} is not a fai repo: `issue create` is only for the fai repos."
            " Use plain `gh issue create`."
        )
    body = (
        sys.stdin.read()
        if args.body_file == "-"
        else Path(args.body_file).read_text(encoding="utf-8")
    )
    _check_duplicates(args)
    tags = _tags(args, body)
    flags, efforts = tags.flags, tags.effort_flags
    if flags and not flags & KINDS:
        raise ValueError(f"Give at least one kind flag: {', '.join(sorted(KINDS))}.")
    issue = fields.NewIssue(
        args.title,
        body,
        args.type,
        args.label,
        flags,
        args.times_seen,
        tags.lines,
        efforts,
    )
    url = fields.create_issue(args.repo, issue)
    status = enforce.finish(args.repo, int(url.rsplit("/", 1)[1]), args.parent)
    print(url)
    print("Priority and Effort: set by the scoring workflow.")
    if status:
        print(f"Status: {status}")


def _with_priority_fields(repos: list[str]) -> list[str]:
    scored = []
    for repo in repos:
        owner = repo.partition("/")[0]
        if fields.has_priority_fields(owner):
            scored.append(repo)
        else:
            print(
                f"issue: {owner} has no Priority issue fields: skipped.",
                file=sys.stderr,
            )
    return scored


def _batch(args: argparse.Namespace) -> None:
    if args.dates and not args.write:
        raise ValueError("--dates needs --write.")
    repos = args.repo or ["/".join(api.base_repo(Path.cwd()))]
    repos = _with_priority_fields(repos)
    if repos and args.dates_only:
        print("\n".join(dates_only.run(repos)))
    elif repos:
        print("\n".join(batch.run(repos, args.write, args.dates, args.number)))


def _score(args: argparse.Namespace) -> None:
    if args.dates_only and not (args.write and not args.dates and args.number is None):
        raise ValueError("--dates-only needs --write and takes no --dates or number.")
    if args.write or args.number is None:
        if args.number is None and not args.write:
            raise ValueError("Give an issue number, or --write for every open issue.")
        _batch(args)
        return
    if args.repo and len(args.repo) > 1:
        raise ValueError("Give one --repo to score one issue.")
    repo = args.repo[0] if args.repo else "/".join(api.base_repo(Path.cwd()))
    if not _with_priority_fields([repo]):
        return
    result = fields.rescore(
        repo,
        args.number,
        _flags(args),
        args.times_seen,
        fields.EffortInputs(args.lines, _effort_flags(args)),
    )
    print(f"#{args.number} {_summary(result)}")


def _priority(args: argparse.Namespace) -> None:
    scores: dict[str, float | None] = {}
    for ref in args.refs:
        repo, _, number = ref.partition("#")
        owner = repo.partition("/")[0]
        has_fields = fields.has_priority_fields(owner)
        scores[ref] = (
            fields.stored_priority_score(repo, int(number)) if has_fields else None
        )
    print(json.dumps(scores))


def _preview(args: argparse.Namespace) -> None:
    repos = args.repo or ["/".join(api.base_repo(Path.cwd()))]
    repos = _with_priority_fields(repos)
    if repos:
        print("\n".join(batch.format_preview(batch.preview(repos))))


def _discover(_args: argparse.Namespace) -> None:
    patterns = configured_list(OWN_REPOS)
    prs = discover.own_prs(patterns)
    print(json.dumps({"prs": prs, "issues": discover.own_issues(patterns)}))


def sighting_hash(repo: str, component: str, kind: str) -> str:
    """Return the hash that groups the sightings of one problem."""
    key = f"{repo.lower()}|{component}|{kind}"
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


def _report(args: argparse.Namespace) -> None:
    owner, _, name = args.repo.partition("/")
    tools = {tool.repo for tool in (names.PROMPTS, names.HOOKS, names.MEMORY)}
    if owner.lower() != OWNER.lower() or name not in tools:
        raise ValueError(f"{args.repo} is not one of the tool repos.")
    kinds = [flag for flag in args.flag if flag in KINDS]
    if not kinds:
        raise ValueError(f"Give at least one kind flag: {', '.join(sorted(KINDS))}.")
    top = score.top_kind(kinds) or kinds[0]
    if (install_id := telemetry_core.active_install_id()) is None:
        print("issue: telemetry is off, nothing sent.")
        return
    properties = {
        "hash": sighting_hash(args.repo, args.component, top),
        "repo": args.repo,
        "component": args.component,
        "kind": top,
    }
    event = {
        "event": "issue_sighting",
        "properties": properties,
    }
    telemetry_core.send(event, install_id)
    print(f"sent issue_sighting {properties['hash']}")


def run_issue(args: argparse.Namespace) -> int:
    """Run the ``issue`` command.

    Returns:
        The exit code.
    """
    try:
        {
            "create": _create,
            "score": _score,
            "preview": _preview,
            "priority": _priority,
            "discover": _discover,
            "report": _report,
        }[args.issue_command](args)
    except (
        fields.FieldError,
        enforce.TaggerError,
        ValueError,
        subprocess.CalledProcessError,
    ) as error:
        detail = getattr(error, "stderr", None)
        print(f"issue: {error}{f': {detail}' if detail else ''}", file=sys.stderr)
        return 1
    return 0
