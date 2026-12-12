# 0001 Frontend classes live in prompts, hooks discovers them

## Status

Proposed

## Context

Frontend facts are split across per-agent `vars.json` files in prompts and protocol classes in hooks.
Code in both repos branches on frontend names to pick behaviour.

## Decision

- Each agent frontend is a Python class in prompts.
- A class declares the frontend's capabilities, including the hook events it registers.
- Frontend classes use inheritance where frontends share behaviour.
- The classes, not `vars.json`, are the source of truth.
- Hooks is the engine only. It discovers the frontends of prompts without importing prompts.
- Template capability checks read their values from the classes.

## Consequences

- Adding an event or capability to one class gives that frontend every feature that needs it.
- The main hook plugins move from hooks into prompts over time.
