# Issue rules

Used by `report-issue.md`, `request.md` and anything else that files or works an issue.

These rules apply only in a repo that a `work.own_repos` pattern matches (`fai-prompts settings get work.own_repos`), or whose issues already use these fields or labels.
Elsewhere MUST follow the repo's own issue rules, such as its contributing guide or issue templates.
MUST NOT change `work.own_repos`: only the user grants write access.

## Content

- An issue MUST hold everything anyone needs to pick it up and finish it, without asking. A design-needed issue MUST state the core idea to design from.
- MUST keep it short and leave out the obvious.
- MUST end with `## Success criteria`: checkable bullets that say when it is done.
  Each bullet MUST state an outcome. MUST NOT name a solution that still needs design, such as a setting or a UI field.
  Put candidate designs in their own `## Ideas` section, before `## Success criteria`.
- MUST link related issues as `#<n>` in the body.
- A pure idea with no research MUST get the `idea` label. Where the repo lacks it: `gh label create idea --color FBCA04 -d "A pure idea, not researched yet" -R <owner/name>`.

## Links

- Before filing, MUST search open issues for a parent the new issue fits under, and file it as that parent's sub-issue.
  Where several open issues share one topic and no parent, MUST draft a parent issue for the user's approval, as for any new issue.
- A PR that is part of a plan or larger work MUST link its issue with `Refs #<n>`. With no issue, MUST file one first.

Numeric id: `gh api repos/<owner>/<repo>/issues/<n> --jq .id`. Node id: the same call with `--jq .node_id`. After filing:

- Blocked by another issue: MUST set it with `gh api -X POST repos/<owner>/<repo>/issues/<n>/dependencies/blocked_by -F issue_id=<blocking id>`.
- Larger work: MUST file a parent issue and each part as a sub-issue with `gh api -X POST repos/<owner>/<repo>/issues/<parent>/sub_issues -F sub_issue_id=<child id>`.

## Fields

- Org-owned repos only. Org fields:
  `gh api graphql -f query='{organization(login:"<owner>"){issueFields(first:20){nodes{... on IssueFieldSingleSelect{id name options{id name}} ... on IssueFieldDate{id name}}}}}'`.
- Set one: `gh api graphql -f i=<node id> -f f=<field id> -f query='mutation($i:ID!,$f:ID!){setIssueFieldValue(input:{issueId:$i,issueFields:[{fieldId:$f,<V>}]}){clientMutationId}}'`,
  with `<V>` as `singleSelectOptionId:"<option id>"` or `dateValue:"YYYY-MM-DD"`.
- Where the org has them, MUST set `Priority flags`, `Est lines` and `Effort flags` on each new issue by the `file-issue` rules.
  MUST NOT set a score, `Priority` or `Effort`: the issue-scoring workflow sets them.
  MUST set `Start date` when work starts.
- Where the org has a `Target date` field, MUST set it on each issue set to `Todo`: the day its work should finish.
  MUST plan the days as short sprints: give each day only the issues that can finish that day.

## Status

- Status ids: `gh api graphql -f query='{repository(owner:"<owner>",name:"<repo>"){planningStatuses(first:20){nodes{id name}}}}'`.
- Set it: `gh api graphql -f query='mutation($i:ID!,$s:ID!){setIssueStatus(input:{issueId:$i,statusId:$s}){issue{status{name}}}}' -f i=<node id> -f s=<status id>`.
  `updateIssue` has no `issueStatusId` argument, so MUST NOT use it.
- MUST set a real status: the mutation cannot clear one.
- MUST set `Todo` on an issue picked for now, else `Backlog` (a new idea or parked work).
- MUST start `Todo` issues in `Target date` order, earliest first. MUST NOT start one while an issue with an earlier date waits unstarted, unless that issue is blocked or waits on the user.
- On starting work on an issue this part covers, MUST set `In progress` with the `setIssueStatus` call, unless it already is or the issue is closed.
  Read it with `gh api repos/<owner>/<repo>/issues/<n> --jq .status.name`.
- MUST set `In progress` when work on it starts, `Done` when it closes as completed, and `Not planned` when it closes as dropped.
- MUST NOT set `In progress`, or any status other than `Done` or `Not planned`, on a closed issue. Check `gh api repos/<owner>/<repo>/issues/<n> --jq .state` first.
  A closed issue keeps its closing status, even where more work on it follows.
- MUST NOT pick an issue for work where `gh api repos/<owner>/<repo>/issues/<n> --jq '.status.category, .assignees[].login'` shows category `started` or an assignee,
  or where an open PR links it. Our own linked PR moves an issue to `In progress`, so MUST check before opening a PR, not after.
- MUST rerun this check right before each push or PR creation for the issue. List its open linked PRs with
  `gh api repos/<owner>/<repo>/issues/<n>/timeline --paginate --jq '.[] | select(.event == "cross-referenced") | .source.issue | select(.pull_request and .state == "open") | .html_url'`.
  Where an open PR already covers the change, MUST NOT push. MUST report that PR to the lead or user instead.
