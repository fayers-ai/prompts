# 0004 Shared core and definition kinds

## Status

Accepted

## Context

Prompts, hooks and memory need component definitions without depending on one another.

## Decision

The new fayers-ai/core repo ships `fai-core`. Prompts, hooks and memory all install it. Core holds data and declarations only: base classes and one file per concrete definition. A definition may have pure methods, such as `parse_event` from ADR 0001. A pure method has no I/O and no side effects. Engines discover definitions through one entry point group.

All component kinds use this pattern: Frontend, Provider, Model, Code host, CI, Code review, Issue tracker, Release target, Telemetry backend, Notifier, Terminal and OS. The OS definitions cover mac and Linux, not Windows. Shipped frontends are antigravity, claude-code, codex, kiro, opencode and pi. Drop Cline.

## Consequences

Prompts owns install and Jinja rendering. Hooks owns dispatch. Memory reads capabilities. No engine dependency cycle is needed. The same pattern makes it easy to add kinds and definitions, including a telemetry backend to replace PostHog.

A uv-workspace monorepo move is a separate, later issue.
