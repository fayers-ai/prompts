---
name: pr-review
description: "Review pending changes against the repo's review instructions, and as a senior developer. Use before pushing, opening a PR, or when asked to review the local diff."
---

# PR Review

## Scope

- MUST run `python3 "{{SKILL_DIR}}/filter_findings.py" --scope`, and review all of its output: uncommitted changes, unpushed commits, the complete diff against the PR base and the default branch,
  and untracked paths.
- MUST NOT redirect or truncate the `--scope` output, such as with `>/dev/null` or `| head`.
- MUST read the contents of each untracked path.
- MUST also review the PR title and body where given.
- MUST read each changed file in full, and the callers, consumers and config of each changed symbol or registry entry. They count as evidence.
- MUST read each issue the PR closes or refs, and check its criteria.

## Rules

- MUST read each review rule file in the repo that matches a changed path. Example: `.github/instructions/*.instructions.md` whose `applyTo` comma-separated globs match. MUST ignore `excludeAgent`.
- MUST check every changed matching path against the rules in its file.
- MUST also follow the rules for each changed language, such as the Python rules, and the repo's own conventions.
- MUST check a prompt change against the change checklist in the repo's AGENTS.md or CONTRIBUTING.md, where one exists.
- MUST find the repo's recorded design docs and decision records, such as links in its README or AGENTS.md, a design folder, or an ADR folder.
  MUST check the diff against them and report a break as a finding that names the principle or record.
  A change that replaces a recorded decision MUST update or add its record.
- MUST check each new or changed prompt rule against the other rules and the rest of its file, for every case and agent target. MUST list what a removal drops.
- MUST check an ADR's base cases, invariants and numbers.
- MUST always also review as a senior developer: correctness, design, naming, edge cases, tests.
  Check the failure paths of side-effecting calls, reverse transitions (draft, dismissed, removed), and stale inputs before a write.
- MUST flag code more specific than needed, and suggest the one generic form. Flag these cases:
  - A class or function that only wraps, specialises or renames a generic one.
  - A type or function named for where it is used.
  - A check on a frontend, provider, repo or model name that a capability or setting could replace.
  - A new helper whose job another helper already does.
  - Near-duplicates across files or languages.
- MUST flag a PR that fixes a user-facing problem and adds no CI test that fails without the fix.
- MUST flag each tautological test, as the testing rules define it, as a finding to fix.
- MUST push back hard on unnecessary changes and unnecessary tests, per the coding rules' smallest change.
  These include an unused extension point, local state a live check can replace, and an unrequested CLI option or doc.
  They also include more than one test per user-facing goal, a test of a layer the goal test already runs,
  or a test not through the public entry point.
- On your own diff before pushing, MUST first make those cuts. Run `git merge-base <base> HEAD`, then check with `git diff --stat <that-sha>` before and after that they shrank it.
  The no-apply rule below covers only the other findings.

## Report

- MUST give each finding a `severity`, a `likelihood` (`likely`, `rare`), `path:line`, and the rule file cited. A general finding cites no rule file.
- MUST NOT pass a `rare` finding that leaves no wrong persistent state, loses no data and exposes no secret through the script. MUST list it on the `DEFERRED:` line, tagged `rare`.
- MUST run `python3 "{{SKILL_DIR}}/filter_findings.py" --help` for the severity scale.
- MUST pipe the findings as a JSON array through the script, and report only its output:

```bash
python3 "{{SKILL_DIR}}/filter_findings.py" <<'JSON'
[{"severity": 2, "likelihood": "likely", "path": "a.py:12", "rule": "...", "text": "..."}]
JSON
```

- MUST pipe `[]` only after reviewing all the `--scope` output. A rebase that leaves the diff unchanged keeps the receipts. If the guard blocks after a rebase, review the current diff again.
- MUST NOT pipe `[]` to hide findings. After findings on a diff, the filter refuses `[]` until the diff changes. To decline one, pipe it again with a `"declined"` reason.
- MUST, on declining a Copilot finding, also change the repo's Copilot review instructions so it stops raising that class.
  They live under `.github/instructions/` or in `.github/copilot-instructions.md`, in the repo or its shared CI repo.
  Where you cannot change them, MUST file an issue for the change.
- MUST NOT report style the repo's formatter or linter already enforces.
- MUST NOT report a finding without evidence in the diff, a new file, PR text, a file read under Scope, or a linked issue.
- MUST NOT report a finding that contradicts the PR's stated intent.
- Output `[]`: say there are no findings.
- MUST suggest fixes for the findings. MUST NOT apply them.
- A review loop (review, fix, re-review) MUST follow `{{SKILL_DIR}}/review-loop.md`.
