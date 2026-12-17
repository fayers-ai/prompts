---
name: tdd
description: Test-driven development with red-green-refactor. Use to build features or fix bugs test-first, or when the user mentions red-green-refactor.
---

# Test-Driven Development

## Philosophy

**Core principle**: Tests should verify behavior through public interfaces, not implementation details. Code can change entirely. Tests shouldn't.

**Good tests** are integration-style: they exercise real code paths through public APIs. They describe _what_ the system does, not _how_ it does it.
A good test reads like a specification - "user can checkout with valid cart" tells you exactly what capability exists. These tests survive refactors because they don't care about internal structure.

**Bad tests** are coupled to implementation.
They mock internal collaborators, test private methods, or verify through external means (like querying a database directly instead of using the interface).
The warning sign: your test breaks when you refactor, but behavior hasn't changed. If you rename an internal function and tests fail, those tests were testing implementation, not behavior.

See [tests.md](tests.md) for examples and [mocking.md](mocking.md) for mocking guidelines.

## Anti-Pattern: Horizontal Slices

**DO NOT write all tests first, then all implementation.** This is "horizontal slicing" - treating RED as "write all tests" and GREEN as "write all code."

This produces **crap tests**:

- Tests written in bulk test _imagined_ behavior, not _actual_ behavior
- You end up testing the _shape_ of things (data structures, function signatures) rather than user-facing behavior
- Tests become insensitive to real changes - they pass when behavior breaks, fail when behavior is fine
- You outrun your headlights, committing to test structure before understanding the implementation

**Correct approach**: One tracer-bullet test per user-facing goal. Write the goal test, then its implementation. Each next goal's test responds to what you learned from the last.
Because you just wrote the code, you know exactly what behavior matters and how to verify it.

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

**You can't test everything.** Test each goal once, through its critical path.

### 2. Tracer Bullet

Write ONE test for the user-facing goal:

```
RED:   Write the goal test -> test fails
GREEN: Write minimal code to pass -> test passes
```

This is your tracer bullet - proves the path works end-to-end.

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
- MUST NOT test helpers or steps the goal test already runs.
- MUST add another test only for another user-facing goal or a reported bug.
- No tests that re-cover a tested path, or for a rename/move - only fix the tests it breaks.
- A refactor MUST rely on existing tests, or add one if none covers it.

### 4. Refactor

After all tests pass, look for [refactor candidates](refactoring.md):

- [ ] Extract duplication
- [ ] Merge or delete overlapping tests - one goal per test, no two covering the same path
- [ ] Test code SHOULD stay smaller than the code it covers - no custom test harness unless unavoidable
- [ ] Deepen modules (move complexity behind simple interfaces)
- [ ] Apply SOLID principles where natural
- [ ] Consider what new code reveals about existing code
- [ ] Run tests after each refactor step

**Never refactor while RED.** Get to GREEN first.

## Checklist

```
[ ] One test per user-facing goal
[ ] Test describes behavior, not implementation
[ ] Test uses public interface only
[ ] Test would survive internal refactor
[ ] Code is minimal for this test
[ ] No speculative features added
```
