---
name: adr
description: Write an architecture decision record (ADR) for a large design decision. Use when a design choice is costly to reverse, or when asked for an ADR or design doc.
---

# Writing an ADR

An ADR records one design decision, the options considered and why one won.

## Where

- Put it in `docs/adr/NNNN-kebab-title.md`. Number it one higher than the highest existing ADR, with four digits.
- Check the existing ADRs first. A new ADR that replaces one sets the old one to `Superseded by NNNN`.
- A human MUST review any change to `docs/adr/`.

## Format

Use these headings, in this order:

- `# NNNN Title`.
- `## Status`: `Proposed`, `Accepted`, `Rejected`, `Deprecated` or `Superseded by NNNN`. Open it as `Proposed`. A human sets `Accepted` after review.
- `## Context`: the problem and the constraints that force a decision, as short bullets. Link related ADRs, issues and PRs.
- `## Decision`: the chosen option in a few sentences. Weigh each option, chosen or rejected, in one line.
- `## Consequences`: what gets easier, what gets harder, and what follow-up work it needs.

## Writing

- Keep it to 30 lines or fewer. Cut anything a reader does not need to understand the decision.
- Leave implementation detail out: file lists, migration steps and edge-case rules. Put them in the implementing PR or the code.
- Keep it to one decision. Split a second decision into its own ADR.
- State facts you checked. Mark an unchecked claim as an assumption.
- Do not edit an `Accepted` ADR to change the decision. Write a new ADR that supersedes it.
