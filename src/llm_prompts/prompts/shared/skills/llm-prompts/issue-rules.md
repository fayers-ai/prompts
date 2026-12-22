# Issue rules

These rules apply only in a repo that a `work.own_repos` pattern matches (`fai-prompts settings get work.own_repos`), or whose issues already use these fields or labels.
Elsewhere MUST follow the repo's issue rules.
MUST NOT change `work.own_repos`.

## Content

- An issue MUST hold everything anyone needs to finish it without asking, including each user-only step (manual step, secret, login).
  A design-needed issue MUST state the core idea to design from.
- MUST keep it short.
- MUST end with `## Success criteria`: checkable bullets that say when it is done.
  Each bullet MUST state an outcome, not a solution that needs design, such as a setting or UI field.
  Put candidate designs in their own `## Ideas` section, before `## Success criteria`.
- MUST link related issues as `#<n>` in the body.
- A pure idea without research MUST get the `idea` label (`gh label create idea -R <owner/name>` if missing).

## Links

- Before filing, MUST search open issues for a parent the new issue fits under, and file it as that parent's sub-issue.
  Where open issues share a topic with no parent, MUST draft one for the user's approval.
- A PR for a plan or larger work MUST link its issue with `Refs #<n>`. With no issue, MUST file one first.

Numeric id: `gh api repos/<owner>/<repo>/issues/<n> --jq .id`. Node id: same call, `--jq .node_id`. After filing:

- Blocked by another issue: MUST set it with `gh api -X POST repos/<owner>/<repo>/issues/<n>/dependencies/blocked_by -F issue_id=<blocking id>`.
- Larger work: MUST file a parent issue and each part as a sub-issue with `gh api -X POST repos/<owner>/<repo>/issues/<parent>/sub_issues -F sub_issue_id=<child id>`.

## Fields

- Org repos only. Org fields:
  `gh api graphql -f query='{organization(login:"<owner>"){issueFields(first:20){nodes{... on IssueFieldSingleSelect{id name options{id name}} ... on IssueFieldDate{id name}}}}}'`.
- List open issues with `Priority` and `Effort` (`gh issue list` cannot show them):
  ```
  gh api graphql --paginate -f query='query($endCursor:String){repository(owner:"<owner>",name:"<repo>"){
  issues(first:100,states:OPEN,after:$endCursor){nodes{number title issueFieldValues(first:9){nodes{
  ... on IssueFieldSingleSelectValue{name field{... on IssueFieldSingleSelect{name}}}}}}
  pageInfo{hasNextPage endCursor}}}}' --jq '.data.repository.issues.nodes[] | [.number, .title,
  (.issueFieldValues.nodes[] | select(.field.name|IN("Priority","Effort")) | .name)] | @tsv'
  ```
- Set one: `gh api graphql -f i=<node id> -f f=<field id> -f query='mutation($i:ID!,$f:ID!){setIssueFieldValue(input:{issueId:$i,issueFields:[{fieldId:$f,<V>}]}){clientMutationId}}'`,
  with `<V>` as `singleSelectOptionId:"<option id>"` or `dateValue:"YYYY-MM-DD"`.
- Where the org has them, MUST set `Priority flags`, `Est lines` and `Effort flags` on each new issue by the `file-issue` rules.
  MUST NOT set a score, `Priority` or `Effort`: the issue-scoring workflow sets them.
  MUST set `Start date` when work starts, unless a workflow does.
- Where the org has `Target date`, MUST set it on each `Todo` issue to its finish day, unless a workflow does.

## Status

- Status ids: `gh api graphql -f query='{repository(owner:"<owner>",name:"<repo>"){planningStatuses(first:20){nodes{id name}}}}'`.
- Set it: `gh api graphql -f query='mutation($i:ID!,$s:ID!){setIssueStatus(input:{issueId:$i,statusId:$s}){issue{status{name}}}}' -f i=<node id> -f s=<status id>`.
  MUST NOT use `updateIssue` for it.
- MUST set a real status: it cannot clear one.
- MUST set `Todo` on an issue picked for now, else `Backlog`. At filing, keep a workflow's Status.
- MUST start `Todo` issues in `Target date` order, earliest first, unless the earlier one is blocked or waits on the user.
- On starting work on a covered issue, MUST set `In progress` with the `setIssueStatus` call, unless it is or the issue is closed.
- MUST set `Done` on completion, `Not planned` on drop.
- On a closed issue, MUST set only `Done` or `Not planned`. Check `gh api repos/<owner>/<repo>/issues/<n> --jq .state` first.
- MUST NOT pick an issue where `gh api repos/<owner>/<repo>/issues/<n> --jq '.status.category, .assignees[].login'` shows category `started` or an assignee,
  or where an open PR links it. Our own linked PR sets `In progress`, so MUST check before opening it.
{% if has_work_tool() %}
- On starting, MUST run `work link <key> <owner>/<repo>#<n> issue`. If refused, pick another.
  With no `work` tool or ask, MUST `gh issue comment <n> -R <owner>/<repo> --body "claim: <session>"`,
  then read `gh api repos/<owner>/<repo>/issues/<n>/comments`. First claim wins, else pick another.
{% else %}
- On starting, MUST claim in the same step: `gh issue comment <n> -R <owner>/<repo> --body "claim: <session>"`,
  then read `gh api repos/<owner>/<repo>/issues/<n>/comments`. First claim wins, else pick another.
{% endif %}
- MUST rerun this check before each push or PR creation for the issue. List its open linked PRs with
  `gh api repos/<owner>/<repo>/issues/<n>/timeline --paginate --jq '.[] | select(.event == "cross-referenced") | .source.issue | select(.pull_request and .state == "open") | .html_url'`.
  Where an open PR covers the change, MUST NOT push and MUST report that PR.
