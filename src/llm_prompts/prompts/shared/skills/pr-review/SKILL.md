---
name: pr-review
description: "Review pending changes against the repo's review instructions, and as a senior developer. Use before pushing, opening a PR, or when asked to review the local diff."
---

# PR Review

## Scope

- MUST run `python3 "{{SKILL_DIR}}/filter_findings.py" --scope` alone, and read its output directly.
  MUST review all of it: uncommitted changes, unpushed commits, the diff against the PR base and the default branch, and untracked paths.
  MUST read every page (`--page N`).
  MUST NOT pipe, redirect or truncate it.
- MUST read each untracked path and review the PR title and body where given.
- MUST read each changed file in full, and the callers, consumers and config of each changed symbol or registry entry, as evidence.
- MUST read each issue the PR closes or refs, and check its criteria.

## Rules

- MUST read each repo review rule file matching a changed path, such as `.github/instructions/*.instructions.md` whose comma-separated `applyTo` globs match. MUST ignore `excludeAgent`.
- MUST check each matching changed path against its file's rules.
- MUST follow the rules for each changed language and the repo's own conventions.
- MUST check a prompt change against the change checklist in the repo's AGENTS.md or CONTRIBUTING.md, if any.
- MUST find the design docs and decision records that apply: the repo's own (README, AGENTS.md, rule files, design and ADR folders) and any it links.
  MUST read each from its source, check the diff against it, and report a break as a finding naming the principle or record.
  MUST check a diff that adds an enum member, capability or setting against their rules.
  A change that replaces a recorded decision MUST update or add its record.
- MUST check each new or changed prompt rule against the other rules and its file, for every case and agent target. MUST list what a removal drops.
- MUST check each gate on prompt text against AGENTS.md's gate rule, and flag a gate whose condition logic has no test for both cases.
- MUST check an ADR's base cases, invariants and numbers.
- MUST review as a senior developer: correctness, design, naming, edge cases, tests.
  Check the failure paths of side-effecting calls, reverse transitions (draft, dismissed, removed), and stale inputs before a write.
- MUST flag code more specific than needed, and suggest the one generic form, including:
  - A class or function that only wraps, specialises or renames a generic one.
  - A type or function named for where it is used.
  - A check on a frontend, provider, repo or model name that a capability or setting could replace.
  - A new helper whose job another helper already does.
  - Near-duplicates across files or languages.
- MUST flag each kept tautological test and each that breaks the testing rule's principle: static content, redundant, brittle or an implementation copy.
- MUST push back hard on unnecessary changes and tests, per the coding rules' smallest change.
  These include an unused extension point, local state a live check can replace, and an unrequested CLI option or doc.
  They include a second test of a behaviour another test covers, a test of a layer the goal test already runs, and a test not through the public entry point.
- On your own diff before pushing, MUST first make those cuts. Check with `git diff --stat $(git merge-base <base> HEAD)` before and after that they shrank it.
  The no-apply rule below covers only the other findings.

## Report

- MUST give each finding a `severity`, a `likelihood` (`likely`, `rare`), `path:line`, and its rule file, if any.
- MUST NOT pass a `rare` finding that leaves no wrong persistent state, loses no data and exposes no secret. MUST list it on the `DEFERRED:` line, tagged `rare`.
- MUST run `python3 "{{SKILL_DIR}}/filter_findings.py" --help` for the severity scale.
- MUST pipe the findings as a JSON array through the script, and report only its output:

```bash
python3 "{{SKILL_DIR}}/filter_findings.py" <<'JSON'
[{"severity": 2, "likelihood": "likely", "path": "a.py:12", "rule": "...", "text": "..."}]
JSON
```

- MUST pipe `[]` only after reviewing all `--scope` output. The pushing session's receipt does not count.
  A rebase keeping the diff keeps the push receipts. Readying needs a clean review of the PR head, so review again after a rebase.
  After a guard block, review the diff again.
- MUST NOT pipe `[]` to hide findings. The filter refuses `[]` after findings until the diff changes. To decline one, pipe it again with a `"declined"` reason.
- MUST, on declining a Copilot finding, change the repo's Copilot review instructions so it stops raising that class.
  They live in `.github/instructions/` or `.github/copilot-instructions.md`, in the repo or its shared CI repo.
  Else MUST file an issue for it.
- MUST NOT report style a formatter or linter enforces.
- MUST NOT report a finding without evidence in the diff, a new file, PR text, a file read under Scope, or a linked issue.
- MUST NOT report a finding that contradicts the PR's stated intent.
- Output `[]`: say there are no findings.
- MUST suggest fixes for the findings. MUST NOT apply them.
- A review loop (review, fix, re-review) MUST follow `{{SKILL_DIR}}/review-loop.md`.
