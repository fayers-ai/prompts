---
name: file-issue
description: File an issue in a repo's tracker, with or without the user's approval first. Use before filing any issue, including a tracking issue or a gap in delivered work.
---

# Filing an issue

- An issue body MUST paraphrase the user's goal. It MUST NOT quote the user's chat messages.
- MUST NOT file outside the user's own repos, as the `verify-before-acting` rule defines them, unless the user says to for that item.
- Before filing, MUST search the tracker for a duplicate or a parent.
  Search open and closed issues and open and merged PRs, with several keyword variants, not one phrase. A duplicate gets no new issue.
- A tracking issue for work you do in one of the user's own repos that is opted in MUST be filed without asking, then reported.
  A repo is opted in only where memory's `user-preferences/tracking-issue-opt-in` entity names it or its owner. Find that entity with `search_all_projects`, as it may live in any project.
  File it in the tracker the repo or memory names, else in the repo host's issues.
- Otherwise MUST show the user the target repo, title and body, and ask the user for approval.
  MUST NOT file the issue before the user approves. Edits requested -> redraft, show again.
- Another tracker: file through its CLI or MCP tool, with the same title and body.
- To file on github.com: `gh issue create -R <owner/name> --title "<title>" --body-file -`,
  adding `--type Bug` for a bug or `--type Feature` otherwise if the owner has issue types (`gh api orgs/<owner>/issue-types`),
  else `--label bug` or `--label enhancement` only if the repo has it (`gh label list -R <owner/name>`).
- On GitHub, MUST follow the `llm-prompts` skill's `issue-rules.md` part before filing (content, parent search) and after it (links, fields, status).
- MUST report the issue URL.
- Filing MUST NOT push, open a PR, or comment on other issues.
