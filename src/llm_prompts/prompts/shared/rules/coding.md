---
roles: lead, reasoner, worker, reviewer
description: Coding guidelines to follow when generating, reviewing, or modifying code
paths: '**/*.py, **/*.ts, **/*.tsx, **/*.js, **/*.jsx, **/*.mjs, **/*.go, **/*.rs, **/*.java, **/*.kt, **/*.rb, **/*.c, **/*.h, **/*.cpp, **/*.cs, **/*.swift, **/*.sh, **/*.toml, **/*.yaml, **/*.yml, **/*.json'
---

# Coding guidelines

- MUST keep code concise but readable. Size limits are ceilings, not targets. MUST make the smallest change that delivers the behaviour, remove redundant code, and fix every caller,
  test and fixture it breaks.
- MUST pick the simplest option that fully works, in this order:
  1. Use what the codebase has, as nearby code does.
  2. Use the standard library or platform, unless the project has its own.
  3. Use an installed dependency. MUST NOT add a new one for a few lines.
  4. Write it as one readable line.
  5. Write new code.
- MUST NOT cut trust-boundary validation, data-loss error handling, security or accessibility.
- Code MUST be self-documenting with descriptive names. Comment only genuinely complex code, and describe only that code.
  A comment or docstring MUST NOT describe the change, its reason or code using it, or restate the code, its name or its declared values.
- MUST add new imports in the SAME edit as their code.
- When a change adds or requires an env var, config key or setting, MUST update every doc, template and manifest listing it in the SAME change.
- Code MUST follow the package's existing style.
- Before a new related file takes a non-root folder from {{ max_files_per_folder - 1 }} to {{ max_files_per_folder }},
  SHOULD put it in an existing or new short-named area subfolder (`<area>/<part>`, not `<area>_<part>`), unless a tool requires a flat layout. MUST NOT regroup existing files unasked.
- MUST NOT mark the task as complete until all focus chain tasks are done.
- Never narrate or describe what you are about to do - just do it.
- MUST write for reuse: merge similar functions or add an interface.
- MUST keep one source of truth per value, rule and gate. MUST change it there and derive the rest at use time.
  MUST NOT split one concern across mechanisms, copies or synced checks.
- Committed text (docs, CLAUDE.md, PR bodies, design decisions) MUST describe only the current state, never a failed approach or removed feature.
- SHOULD NOT assign a variable that adds no clarity. A value used once needs no name.
- SHOULD NOT use magic numbers: where a threshold recurs, derive each use from one named constant.
- MUST NOT change code the task doesn't need. MUST fix issues you notice in code you edit.
  MUST NOT edit another team's or package's code just because yours is nearby. Raise it separately.
- When fixing a bug, MUST fix ALL related issues in its code path. MUST NOT dismiss a pre-existing failure with the same root cause or context.
- MUST fix the root cause, not mask it with a band-aid (special case, retry, suppression or catch-all).
  Where only a band-aid is possible, MUST say so and name the root cause.
- Where git history (log -S, blame or bisect) shows an earlier change caused the bug, MUST name it as `Regressed by <ref>` in the fix's PR or review description, never a commit body.
  MUST NOT write it to an issue or ticket unless the user asked for that write. MUST NOT guess the change.
- Before adding a parameter to a signature, MUST verify the body uses it.
- Before declaring code dead, MUST search the WHOLE workspace.
- After fixing an error you wrote, MUST record the mistake and fix in memory.
- MUST NOT use non-ascii (e.g. emdash).
- In committed files, MUST NOT name collaborators or hardcode user-specific values (aliases, account IDs, stack names) - use a placeholder (`<account-id>`).
- In a globally-distributed instruction or doc, MUST state the action. MUST NOT state behaviour depending on the reader's local config ("this command is auto-approved").
- Before writing a checking tool, MUST check whether one exists.
- SHOULD NOT cap parallelism in code for hardware.
