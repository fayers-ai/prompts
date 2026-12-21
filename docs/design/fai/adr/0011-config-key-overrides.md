# 0011 Config overrides merge at key level in JSON

## Status

Proposed.

## Context

- Builds on [ADR 0010 (#3608)](https://github.com/fayers-ai/prompts/pull/3608), which pins each
  overlay override to an upstream base. Related:
  [#3399](https://github.com/fayers-ai/prompts/issues/3399).
- Install already layers JSON config over core. A whole-file copy in an overlay still freezes every core key it repeats.
- JSON config needs no base, so the pin matters only for other files.

## Decision

A JSON config override holds only the top-level keys it changes. Install combines it with core by
the existing rule for that file. Its lock entry is `{"release": "<core version>", "kind": "keys"}`
with no base.

Rejected: a whole-file override. It freezes core keys.

## Consequences

- Core changes to keys the override does not set reach the combined source.
- A kept key still freezes the core keys nested under it.
- A `keys` entry has no base, so `contribute` refuses it and conflicts show only as migration warnings.
- Follow-up: the install change and a migration that keeps only the changed keys.
