"""Format update messages: release notes and commit subjects for an available update."""

from __future__ import annotations

import re

from llm_prompts.common.cli.display_name import display_name

from ...git.squash_subject import squash_pr_number

CHANGELOG_PREFIX = "Changelog: "


def _format_update_message(
    name: str,
    subjects: list[str] | None,
    local: str | None = None,
    remote: str | None = None,
    cap: int = 20,
    release: tuple[str, str] | None = None,
    changelog: str | None = None,
    sections: list[str] | None = None,
) -> list[str]:
    """Build an update-availability message, listing commit messages when known.

    Args:
        name: The source name, used in the header.
        subjects: Commit messages newer than the local commit, each a subject
            optionally followed by body lines, or ``None`` when the commit list
            could not be determined.
        local: The local commit label, shown in the header with the commit count.
        remote: The remote commit label, shown in the header with the commit count.
        cap: Maximum number of commits to list before truncating.
        release: The installed and available versions, shown in the header.
        changelog: The changelog URL, shown under the header.
        sections: CHANGELOG sections, all listed in place of ``subjects`` when given.

    Returns:
        A single multi-line message listing the commits, body lines indented
        under their subject, or the bare "update available" fallback when
        ``subjects`` is empty/``None``.
    """
    if release:
        local, remote = release
    entries = sections or subjects
    count = len(entries or [])
    commits = f", {count} commit{'s' * (count != 1)}" if count and not release else ""
    versions = f" ({local} -> {remote}{commits})" if local and remote else ""
    links = [f"{CHANGELOG_PREFIX}{changelog}"] if changelog else []
    if not entries:
        return [
            "\n".join([f"[{display_name(name)}] update available{versions}", *links])
        ]

    shown = sections or entries[:cap]
    lines = [f"[{display_name(name)}] update available{versions}:", *links]
    lines.extend("- " + subject.replace("\n", "\n  ") for subject in shown)
    if len(entries) > len(shown):
        lines.append(f"... and {len(entries) - len(shown)} more")
    return ["\n".join(lines)]


_RELEASE_TAG = re.compile(r"v(\d+)\.(\d+)\.(\d+)")


def release_version(tag: str) -> tuple[int, ...] | None:
    """Return the version numbers of a stable ``vX.Y.Z`` tag, or ``None`` for any other tag."""
    return tuple(map(int, m.groups())) if (m := _RELEASE_TAG.fullmatch(tag)) else None


_CHANGELOG_SECTION = re.compile(r"^## \[(\d+)\.(\d+)\.(\d+)\]", re.MULTILINE)


def release_notes(changelog: str, old: str, new: str) -> list[str]:
    """Return the CHANGELOG sections of the releases after tag ``old`` up to tag ``new``, newest first, without blank lines."""
    low, high = release_version(old), release_version(new)
    if low is None or high is None:
        return []
    starts = list(_CHANGELOG_SECTION.finditer(changelog))
    ends = [start.start() for start in starts[1:]] + [len(changelog)]
    return [
        "\n".join(
            line for line in changelog[start.start() : end].splitlines() if line.strip()
        )
        for start, end in zip(starts, ends, strict=False)
        if low < tuple(map(int, start.groups())) <= high
    ]


_SQUASHED_MERGE_PREFIX = "* Merge "
_SQUASHED_COMMIT_PREFIX = "* "
_MORE_SUFFIX = re.compile(r" \(\+\d+ more\)(?= \(#\d+\)$|$)")


def _commit_entry(lines: list[str]) -> str:
    """Return a commit's subject and the squashed commits its body lists, minus merge commits.

    A squash commit whose body lists its squashed commits is headed by its PR
    number instead of its subject; any other subject loses its "(+N more)" count.
    """
    subject, *rest = lines
    body = [
        line.rstrip()
        for line in rest
        if line.startswith(_SQUASHED_COMMIT_PREFIX)
        and not line.startswith(_SQUASHED_MERGE_PREFIX)
    ]
    if (pr := squash_pr_number(subject)) is not None and body:
        subject = f"PR #{pr}"
    else:
        subject = _MORE_SUFFIX.sub("", subject.rstrip())
    return "\n".join([subject, *body])
