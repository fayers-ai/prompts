---
roles: reasoner, worker, reviewer
description: Guidelines for writing and changing tests
paths: '**/test_*.py, **/conftest.py, **/*_test.*, **/*.test.*, **/*.spec.*, **/tests/**, **/test/**'
---

# Test authoring guidelines

- Tests check the system's behaviour from outside, through the interface its users or callers rely on. They do not check each function, class or step.
  A refactor that keeps behaviour MUST change no test. The number of tests follows behaviours, not code size.
  Sources: Ian Cooper, "TDD, where did it all go wrong", and Kent Beck's Test Desiderata (structure-insensitive).
  Unit tests written while building are scaffolding. MUST delete all of them once the build is done.
  Keep one behaviour test per user-facing goal, plus one per extra interface that reaches the goal through its own code.
  A test earns its place only where it catches a real bug no other test or check catches. Four kinds break the principle.
  Static content: fixed values no code computes, such as a sentence in a prompt file.
  Redundant tests: a second test of a behaviour another test covers, even a full copy per interface. Keep the tests the rule above allows.
  Brittle tests: they fail on a harmless wording or format change.
  Implementation copies: tests of how, not what, such as which helper is called, the order of steps, or an expected value recomputed with the code's own logic.
  Fix a brittle test by asserting the behaviour it guards. Delete it only where nothing real is left to assert.
  Tests of real output, rendered output included, and of gate conditions are fine.
- Unit tests SHOULD mock at system boundaries: the filesystem, subprocesses, git, the network, the clock, external services and third-party libraries.
- Integration tests MUST use the real dependencies.
- MAY use the real thing where a mock costs more than it buys, or where the project's existing tests do not mock.
- MUST NOT mock our own modules.
- Tests cover our code only. MUST NOT test a built-in or external library.
- Test behaviour, not syntax. E.g. do not test that a config has specific defaults. A test MUST fail when the behaviour it covers is reverted.
  MUST NOT delete or weaken a test unless an equal one replaces it, or it is scaffolding, static content, redundant or an implementation copy.
- MUST NOT write or keep a tautological test, in any language or repo.
  It asserts a constant, restates the literal values or structure the code declares, or asserts only what a mock returns.
  It cannot fail unless someone edits that value.
- MUST NOT duplicate behaviour in a test definition - always test the live code.
- MUST NOT couple a test to dynamic external state (live service status, registries, dates). Derive expectations from the source of truth the code reads, and assert the invariant, not a snapshot.
- Keep the real-world case that motivated a change OUT of the test suite - reproduce it with a generic synthetic fixture the test builds itself (neutral names, a temp directory).
- A new user-facing goal or bug fix gets a test only where it checks behaviour through the interface callers use
  and no other test or check covers it. MUST NOT test internal helpers or layers the goal test already runs.
  MUST extend existing tests where possible, otherwise follow existing patterns.
- MUST NOT write one test per item. Cover a repeated case once, and parametrise only when cases differ.
- MUST NOT copy a production mapping or config table into a test. Assert one representative case.
- Tests SHOULD be as few and as small as the behaviour allows.
- Tests MUST cover the states the code meets in real use, not only a fresh setup.
