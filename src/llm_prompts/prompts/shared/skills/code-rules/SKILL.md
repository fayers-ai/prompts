---
name: code-rules
description: "Check changed code and tests against the coding rules and fix what is in scope. Use while writing code, before a commit, or when asked to check code quality."
---

# Code rules check

- Scope is the changeset: `git -P diff` plus `git -P diff @{u}..`. MUST NOT check or fix code outside it.
- MUST run the repo's own linters on the changed files first and fix their findings. MUST NOT add a linter or config the repo lacks. Prose only.

## Judgment checks

- Each behaviour has one source of truth. A copy of existing logic MUST become a call to it. Prose only.
- Specific behaviour lives in a shared area or an overridable stub. Code is as generic as it can be. Prose only.
- Code MUST NOT be more specific than it needs to be. Prose only. Flag each of these and replace it with the generic form:
  - A class or function that only wraps, specialises or renames a generic one, such as a domain mixin over a generic name mixin and its helper.
  - A type or function named for its place of use, not its job.
  - Branching on a frontend, provider, repo or model name when a capability or setting would do.
  - A new helper whose job an existing helper already does.

  The pre-push gate also reports duplicate code in the changed lines, across files and languages.
- A long file or function MUST be split. For a file, consider several files or a new module folder. Near-duplicate code MUST be shared.
  Tool: `just file-length`, ruff `too-many-statements` and `just duplicates`.
- A comment or docstring MUST NOT restate the code, its name or its declared values, or the description of the change. A comment is allowed only where the code would mislead without it. Prose only.
  Ruff `ERA001` catches commented-out code.
- Control flow MUST stay simple. Deep nesting and long chains of conditions MUST be flattened.
  Tool: ruff `complex-structure`, `too-many-branches` and `too-many-nested-blocks`.

## Test checks

- No second test of a behaviour another test covers. Tests that can cover several things MUST be merged. Prose only.
- MUST delete a test for code that needs none or that other tests already cover. Prose only.
- MUST delete a static-content or tautological test: one that asserts constants, a sentence in a prompt file, or the code's literal values.
  Tool: ruff `comparison-of-constant` and `comparison-with-itself` catch constant asserts. The rest is prose.
- MUST rewrite a brittle test (fails on a harmless wording or format change) to assert the behaviour it guards. Drop it only if no behaviour remains. Prose only.
- MUST delete an implementation copy: a test of how the code works, not what it does. Tests check behaviour from outside and a refactor changes no test. Prose only.
- A test MUST assert something. Tool: `tests/lint/test_tests_assert.py`.

## Fixing

- MUST fix only the changed lines and what they directly touch. A problem in older code goes in a TODO. Prose only.
- MUST keep behaviour the same and run the tests that cover each fix, then the tests the testing rules name before push. Tool: the commit guard blocks a commit without a fresh check pass.
