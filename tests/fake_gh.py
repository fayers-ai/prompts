#!/usr/bin/env python3
"""A fake ``gh`` for the contribute worktree tests: state lives in the JSON file named by GH_FAKE."""

import json
import os
import re
import subprocess
import sys
from typing import Any


def load() -> dict[str, Any]:
    with open(os.environ["GH_FAKE"], encoding="utf-8") as handle:
        state: dict[str, Any] = json.load(handle)
    return state


def save(state: dict[str, Any]) -> None:
    with open(os.environ["GH_FAKE"], "w", encoding="utf-8") as handle:
        json.dump(state, handle)


def option(argv: list[str], name: str) -> str:
    return argv[argv.index(name) + 1]


def remote_tip(branch: str) -> str:
    done = subprocess.run(
        [
            "git",
            "--git-dir",
            os.environ.get("GH_FAKE_ORIGIN", ""),
            "rev-parse",
            f"refs/heads/{branch}",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    return done.stdout.strip()


def view(number: str, pr: dict[str, Any]) -> dict[str, Any]:
    return {
        "number": int(number),
        "state": pr["state"],
        "isDraft": pr["isDraft"],
        "title": pr["title"],
        "body": pr["body"],
        "url": f"https://github.com/o/r/pull/{number}",
        "headRefName": pr["headRefName"],
        "headRefOid": pr.get("headRefOid") or remote_tip(pr["headRefName"]),
        "reviewDecision": pr.get("reviewDecision"),
        "isInMergeQueue": bool(pr.get("queued")),
    }


def rest_read(argv: list[str], state: dict[str, Any]) -> str | None:
    login = state.get("login", "")
    if argv[:2] == ["api", "user"]:
        return json.dumps({"login": login})
    if argv[:3] == ["api", "--paginate", "--slurp"] and "/pulls?" in argv[3]:
        pulls = [
            {"number": int(n), "head": {"ref": pr["headRefName"]}}
            | {"user": {"login": pr.get("author", login)}}
            for n, pr in state["prs"].items()
            if pr["state"] == "OPEN"
        ]
        return json.dumps([pulls])
    if argv[:4] == ["api", "-X", "GET", "user"]:
        return str(login)
    if argv[:3] == ["api", "-X", "GET"] and "/pulls?" in argv[3]:
        prs = state["prs"].values()
        authors = [pr.get("author", login) for pr in prs if pr["state"] == "OPEN"]
        return "\n".join(authors)
    return None


def one_pr(argv: list[str], state: dict[str, Any]) -> int:
    number = option(argv, "-F").removeprefix("number=")
    found = {
        "id": f"PR_{number}",
        "isDraft": state["prs"][number]["isDraft"],
        "autoMergeRequest": None,
        "mergeQueueEntry": None,
    }
    print(json.dumps({"data": {"repository": {"pullRequest": found}}}))
    save(state)
    return 0


def main(argv: list[str]) -> int:
    state = load()
    state["calls"].append(argv)
    if argv[:3] == ["api", "graphql", "--paginate"]:
        for pr in state["prs"].values():
            if pr["state"] == "OPEN" and pr.get("queued"):
                print(1)
    elif argv[:2] == ["api", "graphql"]:
        query = next(arg for arg in argv if arg.startswith("query="))
        if "pullRequest(number: $number)" in query:
            return one_pr(argv, state)
        aliases = {}
        for number in re.findall(r"pr(\d+): pullRequest", query):
            pr = state["prs"].get(number)
            aliases[f"pr{number}"] = view(number, pr) if pr else None
        print(json.dumps({"data": {"repository": aliases}}))
    elif argv[0] == "api" and (text := rest_read(argv, state)) is not None:
        print(text)
    elif argv[:2] == ["pr", "create"]:
        head = option(argv, "--head").split(":")[-1]
        if state.get("create_errors"):
            print(state["create_errors"].pop(0), file=sys.stderr)
            save(state)
            return 1
        if any(
            pr["headRefName"] == head and pr["state"] == "OPEN"
            for pr in state["prs"].values()
        ):
            save(state)
            print(f"a pull request for branch {head} already exists", file=sys.stderr)
            return 1
        number = str(state["next"])
        state["next"] += 1
        state["prs"][number] = {
            "state": "OPEN",
            "isDraft": "--draft" in argv,
            "title": option(argv, "--title"),
            "body": option(argv, "--body"),
            "headRefName": head,
        }
        print(f"https://github.com/o/r/pull/{number}")
    elif argv[:2] == ["pr", "edit"]:
        pr = state["prs"][argv[2]]
        if "--add-label" in argv:
            pr.setdefault("labels", []).append(option(argv, "--add-label"))
        else:
            pr["title"] = option(argv, "--title")
            pr["body"] = option(argv, "--body")
    elif argv[:2] == ["pr", "ready"]:
        state["prs"][argv[2]]["isDraft"] = "--undo" in argv
    elif argv[:2] == ["pr", "view"] and "commits" in argv:
        items = state["prs"][argv[2]].get("commits", [])
        print(
            json.dumps(
                {
                    "commits": [
                        {
                            "oid": sha,
                            "messageHeadline": subject,
                            "messageBody": "",
                            "authoredDate": "2023-11-14T00:00:00Z",
                        }
                        for sha, subject in items
                    ]
                }
            )
        )
    elif argv[:2] == ["pr", "view"]:
        number = next(
            n for n, pr in state["prs"].items() if argv[2] in (n, pr["headRefName"])
        )
        labels = [{"name": name} for name in state["prs"][number].get("labels", [])]
        print(json.dumps({"number": int(number), "labels": labels}))
    elif argv[:2] == ["pr", "list"]:
        print(
            json.dumps(
                [
                    view(n, pr)
                    for n, pr in state["prs"].items()
                    if option(argv, "--state") in ("all", pr["state"].lower())
                ]
            )
        )
    elif argv[:2] == ["repo", "view"]:
        print(json.dumps({"viewerPermission": "WRITE", "nameWithOwner": "o/r"}))
    save(state)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
