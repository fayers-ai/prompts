"""Drop low-severity pr-review findings."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from typing import Any

KEEP_MAX = 3
FINDINGS_REFUSED = 2
UNREAD_SCOPE = "The --scope output was thrown away or cut short, so no scope receipt was stored. Run --scope again with its whole output shown, and review it."
PAGE_BYTES = 40000
SCALE = (
    "Severity 1-5: 1 breaks behaviour or security, 2 bug or rule violation, 3 should fix, 4 minor, 5 nitpick."
    ' Add "message": "<sha>" to a finding about only that commit\'s message (true under --commit).'
)


def filter_findings(findings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    kept = [
        f
        for f in findings
        if f["severity"] <= KEEP_MAX and not str(f.get("declined", "")).strip()
    ]
    return sorted(kept, key=lambda f: f["severity"])


def receipt_for(findings: list[dict[str, Any]]) -> str:
    """Return the receipt for findings that all passed the filter: clean, declined, or named where every declined one is rare."""
    declined = [f for f in findings if str(f.get("declined", "")).strip()]
    if not declined:
        return "clean"
    rare = all(f.get("likelihood") == "rare" for f in declined)
    return "named" if rare else "declined"


def parse_findings(text: str) -> list[dict[str, Any]]:
    findings = json.loads(text)
    if not isinstance(findings, list):
        raise TypeError("input must be a JSON array")
    for finding in findings:
        severity = finding.get("severity") if isinstance(finding, dict) else None
        if type(severity) is not int or not 1 <= severity <= 5:
            raise ValueError(f"bad finding {finding!r}")
    return findings


def run(*command: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(list(command), capture_output=True, text=True, check=check)


def git(*args: str) -> str:
    return run("git", *args).stdout


def default_branch() -> str:
    return git("symbolic-ref", "--short", "refs/remotes/origin/HEAD").strip()


def pr_base() -> str:
    command = ["gh", "pr", "view", "--json", "baseRefName", "--jq", ".baseRefName"]
    try:
        pr = run(*command, check=False)
    except FileNotFoundError:
        pr = None
    if pr and pr.returncode == 0:
        return f"origin/{pr.stdout.strip()}"
    return default_branch()


def message_shas(findings: list[dict[str, Any]], commit: str = "") -> list[str]:
    """Return the commits whose message a finding is about, `true` meaning the --commit one."""
    shas = [
        commit if f["message"] is True else str(f["message"])
        for f in findings
        if f.get("message") and (f["message"] is not True or commit)
    ]
    return list(dict.fromkeys(shas))


def write_receipt(receipt: str, commit: str = "") -> int:
    message = f"Could not store the {receipt} review receipt."
    command = [
        "fai-prompts",
        "review-receipt",
        receipt,
        *(["--commit", commit] if commit else []),
    ]
    try:
        result = run(*command, check=False)
    except FileNotFoundError:
        print(f"{message} llm-prompts was not found.", file=sys.stderr)
        return 0
    if result.returncode:
        detail = f"exit code {result.returncode}"
        if result.stderr.strip():
            detail += f": {result.stderr.strip()}"
        print(f"{message} ({detail})", file=sys.stderr)
    return result.returncode


def stdout_is_read() -> bool:
    try:
        return not os.path.samestat(
            os.fstat(sys.stdout.fileno()), Path(os.devnull).stat()
        )
    except (OSError, ValueError):
        return True


def scope(commit: str = "") -> str:
    if commit:
        return f"## Commit {commit}\n{git('show', '--format=%H %s%n', commit)}\n"
    base = pr_base()
    sections = {"Uncommitted changes": git("diff", "HEAD")}
    if (
        run("git", "rev-parse", "--abbrev-ref", "@{u}", check=False).returncode == 0
        and run(
            "git", "merge-base", "--is-ancestor", "@{u}", "HEAD", check=False
        ).returncode
        == 0
    ):
        sections["Unpushed commits"] = git("diff", "@{u}...HEAD")
    for branch in dict.fromkeys([base, default_branch()]):
        sections[f"Diff against {branch}"] = git("diff", f"{branch}...HEAD")
    sections["Untracked files"] = git(
        "ls-files", "--others", "--exclude-standard", "--", ":/"
    )
    return "".join(f"## {title}\n{body}\n" for title, body in sections.items())


def paginate(report: str) -> list[str]:
    """Split the report into pages of at most PAGE_BYTES bytes, on line boundaries.

    Returns:
        The pages, at least one.
    """
    chunks: list[bytes] = []
    for line in report.encode().splitlines(keepends=True):
        rest = line
        while len(rest) > PAGE_BYTES:
            cut = PAGE_BYTES
            while cut > 0 and (rest[cut] & 0xC0) == 0x80:
                cut -= 1
            chunks.append(rest[:cut])
            rest = rest[cut:]
        chunks.append(rest)
    pages = [b""]
    for chunk in chunks:
        if len(pages[-1]) + len(chunk) > PAGE_BYTES:
            pages.append(b"")
        pages[-1] += chunk
    return [page.decode() for page in pages]


def print_scope(page: int, commit: str = "") -> int:
    try:
        report = scope(commit)
    except subprocess.CalledProcessError as error:
        command = " ".join(error.cmd)
        print(f"{command} failed: {error.stderr.strip()}", file=sys.stderr)
        return 1
    pages = paginate(report)
    total = len(pages)
    if not 1 <= page <= total:
        print(
            f"No page {page}: the --scope report has {total} page(s).",
            file=sys.stderr,
        )
        return 1
    out = f"Page {page} of {total}.\n{pages[page - 1]}"
    if page < total:
        if not out.endswith("\n"):
            out += "\n"
        out += f"Output was cut: run `filter_findings.py --scope --page {page + 1}` for the rest.\n"
    try:
        print(out, end="", flush=True)
    except BrokenPipeError:
        read = False
    else:
        read = stdout_is_read()
    if not read:
        print(UNREAD_SCOPE, file=sys.stderr)
        return 1
    if page == total:
        write_receipt("scope", commit)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=SCALE)
    parser.add_argument(
        "--scope",
        action="store_true",
        help="print the diffs and untracked paths to review, one page at a time",
    )
    parser.add_argument(
        "--page",
        type=int,
        default=1,
        help="with --scope, the page to print (default 1). Read every page",
    )
    parser.add_argument(
        "--commit",
        default="",
        metavar="SHA",
        help="review only this commit's diff; with --scope print it, else record the receipts for it",
    )
    args = parser.parse_args()
    if args.scope:
        return print_scope(args.page, args.commit)
    try:
        findings = parse_findings(sys.stdin.read())
    except (TypeError, ValueError) as error:
        print(f"{error}. {SCALE}", file=sys.stderr)
        return 1
    kept = filter_findings(findings)
    print(json.dumps(kept, indent=2))
    messages = message_shas(kept, args.commit)
    code = [f for f in kept if not f.get("message")] + [
        f for f in kept if f.get("message") is True and not args.commit
    ]
    if kept:
        if code:
            write_receipt("findings", args.commit)
        for sha in messages:
            if write_receipt("message-findings", sha) and not code:
                write_receipt("findings", args.commit)
        return 0
    if write_receipt(receipt_for(findings), args.commit) == FINDINGS_REFUSED:
        print(
            "An earlier review of this diff left findings. Fix them, or pipe them again with a non-empty declined reason.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
