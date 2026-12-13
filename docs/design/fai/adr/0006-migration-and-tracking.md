# 0006 Migration and tracking

## Status

Accepted

## Context

The migration spans repos. Each step needs a reviewable scope and a place in the dependency order.

## Decision

1. Ship core with base classes, definitions and entry point discovery.
2. Land the shared name check with its per-file count allowlist.
3. Migrate prompts install, then templates in groups, then the size guard, hooks and memory. Design and migrate the other kinds alongside frontends.
4. After the frontend migration, move hook plugins from hooks to prompts. Start with the plugins least coupled to hooks internals.

## Consequences

Use a new Epic issue type for [#2872](https://github.com/fayers-ai/prompts/issues/2872). Give the Epic a Feature sub-issue per phase or area. Give each Feature a Task sub-issue per PR-sized step. Record the order with blocked-by links. Use a roadmap view in org project #1, not milestones.
