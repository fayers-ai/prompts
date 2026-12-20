---
name: tdd
description: Test-driven development with red-green-refactor. Use to build features or fix bugs test-first, or when the user mentions red-green-refactor.
---

# Test-Driven Development

## Philosophy

**Core principle**: Tests should verify behavior through public interfaces, not implementation details. Code can change entirely. Tests shouldn't.

**Good tests** are integration-style: they exercise real code paths through public APIs and describe _what_ the system does.
A good test reads like a specification: "user can checkout with valid cart". It survives refactors.

**Bad tests** are coupled to implementation: they mock internal collaborators, test private methods, or query a database directly.
Warning sign: it breaks on a same-behavior refactor.

See [tests.md](tests.md) for examples and [mocking.md](mocking.md) for mocking guidelines.

## Anti-Pattern: Horizontal Slices

**DO NOT write all tests first, then all implementation.** This is "horizontal slicing" - treating RED as "write all tests" and GREEN as "write all code."

This produces **crap tests**:

- Bulk tests check _imagined_ behavior, not _actual_ behavior
- You test the _shape_ of things (data structures, signatures), not user-facing behavior
- Tests become insensitive to real changes - they pass when behavior breaks, fail when behavior is fine

**Correct approach**: One tracer-bullet test per user-facing goal, none where Step 2 says no test.
Write the goal test, then its implementation. Each next goal's test responds to what you learned from the last.

```
WRONG (horizontal):
  RED:   test1, test2, test3, test4, test5
  GREEN: impl1, impl2, impl3, impl4, impl5

RIGHT (one test per goal):
  RED->GREEN: goal1 test->impl1
  RED->GREEN: goal2 test->impl2
  ...
```

## Workflow

### 1. Planning

When exploring the codebase, use the project's domain glossary so that test names and interface vocabulary match the project's language, and respect ADRs in the area you're touching.

Before writing any code:

- [ ] Confirm with user what interface changes are needed
- [ ] Identify opportunities for [deep modules](deep-modules.md) (small interface, deep implementation)
- [ ] Design interfaces for [testability](interface-design.md)
- [ ] List the user-facing goals (usually one per change), not implementation steps
- [ ] Get user approval on the plan

Ask: "What should the public interface look like?"

### 2. Tracer Bullet

Step 5 keeps the tests the testing rule allows. Extra unit tests MAY be scaffolding while you build:

```
RED:   Write the goal test -> test fails
GREEN: Write minimal code to pass -> test passes
```

Where only a test the testing rule bans could cover the goal, or an existing test or check already covers it, write no new test and say so.

To prove a test fails without the fix, MUST NOT use `git stash`, as worktrees share one stash list. Save the diff instead:

```
p=$(mktemp)                          # per-run path, not shared
git add -N <fix paths>               # count new files too, skip the test
git diff HEAD -- <fix paths> > "$p"  # save the fix, staged or not
git apply -R "$p"                  # drop it, keep the new test
<run the test>                       # must fail
git apply "$p"                     # restore the fix
```

### 3. Goal test

- For a REPORTED bug, MUST first reproduce the symptom in a harness matching how code runs. Where you cannot, say so and keep investigating. MUST NOT ship a speculative fix.
- The tracer-bullet test is the goal test. Write only enough code to pass it, then refactor.
- Beyond scaffolding that Step 5 deletes, MUST keep another test only as the testing rule allows, or for a reported bug.
- A refactor MUST rely on existing tests. Any test added first is a behaviour test through the caller interface, added before the refactor starts.

### 4. Refactor

After all tests pass, look for [refactor candidates](refactoring.md):

- [ ] Extract duplication
- [ ] Deepen modules (move complexity behind simple interfaces)

Run tests after each refactor step. **Never refactor while RED.** Get to GREEN first.

### 5. Prune

Delete every test the testing rule says to delete, scaffolding included. Rewrite brittle tests to assert the behaviour.

## Checklist

```
[ ] Tests kept follow the testing rule (none where Step 2 says so)
[ ] Test describes behavior, not implementation
[ ] Code is minimal, no speculative features
```
