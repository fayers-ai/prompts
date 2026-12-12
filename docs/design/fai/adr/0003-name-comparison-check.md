# 0003 Name comparison check

## Status

Proposed

## Context

Prompts holds about 41 Python frontend name comparisons and 146 `AGENT ==` template branches.
Removing them in one change is too large to review.

## Decision

- A rule in `.github/AGENTS.shared.md` applies the principle to every fai repo.
- A CI check fails on a new name comparison outside a frontend's or model's own definition.
- Existing comparisons go in a shrink-only allowlist, which only ever loses entries.
- They migrate one area per PR. Each PR removes its area's allowlist entries.

## Consequences

- New code cannot add a name comparison.
- The allowlist shows the migration left to do.
