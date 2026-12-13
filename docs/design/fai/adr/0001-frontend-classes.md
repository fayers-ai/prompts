# 0001 Frontends and capabilities

## Status

Accepted

## Context

Install, templates, hooks and memory need the same facts about a frontend.

## Decision

Each frontend has one file in core. It gives the frontend's name, capabilities, install paths and formats. Its `parse_event` method parses its hook JSON when it supports hooks. These definitions replace `vars.json`.

Use typed attributes and the core `Capability` enum. Never use free-text capability names. Derive a capability from the implementation whenever possible. For example, a frontend supports hooks if it implements `parse_event`. Declare only what cannot be derived.

Define one capability per user-visible behaviour, not per mechanism. Before adding one, check that no existing capability covers it. Path-scoped rules and session `load_when` share one conditional-loading capability with a typed list of condition kinds.

Templates use `has(Capability.SUBAGENTS)` for a capability and `frontend.<attr>` for a value. Use only core enums, never frontend name checks.

## Consequences

Add a frontend by adding one core file. To add hook support to codex, implement `parse_event` in its existing file. No engine needs a codex branch.
