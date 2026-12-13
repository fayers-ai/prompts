---
name: adr
description: Write an architecture decision record (ADR) for a large design decision. Use when a design choice is costly to reverse, or when asked for an ADR or design doc.
---

# Writing an ADR

An ADR records one design decision, the options considered and why one won.

## Where

- Put it in `docs/adr/NNNN-kebab-title.md`. Number it one higher than the highest existing ADR, with four digits.
- Check the existing ADRs first. A new ADR that replaces one sets the old one to `Superseded by NNNN`.
- A PR that touches `docs/adr/` needs tier human.

## Format

Use these headings, in this order:

- `# NNNN Title`.
- `## Status`: `Proposed`, `Accepted`, `Rejected`, `Deprecated` or `Superseded by NNNN`. Open it as `Proposed`. A human sets `Accepted` after review.
- `## Context`: the problem and the constraints, as short bullets. Link related ADRs, issues and PRs. For two or more options, add a table with one row per option and one column per criterion.
- `## Decision`: the chosen option and its rules. Show a layout or interface in a code block where it helps. Name the options you rejected.
- `## Consequences`: what gets easier, what gets harder, and what follow-up work it needs.

## Writing

- Keep it to one decision. Split a second decision into its own ADR.
- State facts you checked. Mark an unchecked claim as an assumption.
- Do not edit an `Accepted` ADR to change the decision. Write a new ADR that supersedes it.
