# 0001 Frontend classes live in prompts, hooks discovers them

## Status

Proposed

## Context

Frontend facts are split across per-agent `vars.json` files in prompts and protocol classes in hooks.
Hook behaviour differs per frontend in both repos.
Code in both repos branches on frontend names to pick behaviour.

## Decision

- Each agent frontend is a Python class in prompts.
- A class declares the frontend's capabilities, including the hook events it registers.
- Frontend classes use inheritance where frontends share behaviour.
- The classes are the only source of truth. `vars.json` is dropped entirely.
- Hook behaviour is generic once frontend events are normalised. It lives in prompts.
- Hooks is the engine only and holds no frontend-specific behaviour. It discovers the frontends of prompts without importing prompts.
- Template capability checks read their values from the classes.

## Consequences

- Adding an event or capability to one class gives that frontend every feature that needs it.
- The hook plugins move from hooks into prompts.
