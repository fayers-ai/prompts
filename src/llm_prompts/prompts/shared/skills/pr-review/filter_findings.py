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
SCALE = "Severity 1-5: 1 breaks behaviour or security, 2 bug or rule violation, 3 should fix, 4 minor, 5 nitpick."


def filter_findings(findings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    kept = [
        f
        for f in findings
        if f["severity"] <= KEEP_MAX and not str(f.get("declined", "")).strip()
    ]
    return sorted(kept, key=lambda f: f["severity"])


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


def write_receipt(receipt: str) -> int:
    message = f"Could not store the {receipt} review receipt."
    try:
        result = run("fai-prompts", "review-receipt", receipt, check=False)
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


def scope() -> str:
    base = pr_base()
    sections = {"Uncommitted changes": git("diff", "HEAD")}
    if run("git", "rev-parse", "--abbrev-ref", "@{u}", check=False).returncode == 0:
        sections["Unpushed commits"] = git("diff", "@{u}...HEAD")
    for branch in dict.fromkeys([base, default_branch()]):
        sections[f"Diff against {branch}"] = git("diff", f"{branch}...HEAD")
    sections["Untracked files"] = git(
        "ls-files", "--others", "--exclude-standard", "--", ":/"
    )
    return "".join(f"## {title}\n{body}\n" for title, body in sections.items())


def main() -> int:
    parser = argparse.ArgumentParser(description=SCALE)
    parser.add_argument(
        "--scope",
        action="store_true",
        help="print the diffs and untracked paths to review",
    )
    if parser.parse_args().scope:
        try:
            report = scope()
        except subprocess.CalledProcessError as error:
            command = " ".join(error.cmd)
            print(f"{command} failed: {error.stderr.strip()}", file=sys.stderr)
            return 1
        try:
            print(report, end="", flush=True)
        except BrokenPipeError:
            read = False
        else:
            read = stdout_is_read()
        if not read:
            print(UNREAD_SCOPE, file=sys.stderr)
            return 1
        write_receipt("scope")
        return 0
    try:
        findings = parse_findings(sys.stdin.read())
    except (TypeError, ValueError) as error:
        print(f"{error}. {SCALE}", file=sys.stderr)
        return 1
    kept = filter_findings(findings)
    print(json.dumps(kept, indent=2))
    if kept:
        write_receipt("findings")
    elif (
        write_receipt(
            "declined"
            if any(str(f.get("declined", "")).strip() for f in findings)
            else "clean"
        )
        == FINDINGS_REFUSED
    ):
        print(
            "An earlier review of this diff left findings. Fix them, or pipe them again with a non-empty declined reason.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
