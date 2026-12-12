# fai core principles

Agents and users read this page first. It holds normative rules only.
Every fai repo follows it. The hooks and memory repos link here.

## Principles for all of fai

These apply to everything in fai, not only to the topics below.

- Program to an interface, not an implementation. Ask what a thing can do, never what it is.
- Single source of truth. When a change can go in one place or in many, choose one place.
- Humans can read it. All design, code and templates MUST be easy for a human to read and understand.

## Capability-based design

This is the first principle above, applied to every component.
A component is anything with its own definition, such as a frontend, git host, tracker or model.

The design follows SOLID. All five principles apply.

- Code adapts to the capabilities each component declares.
- Code MUST NOT branch on a component, repo or user name.
- A name comparison is allowed only inside that component's own definition.
- Describing a new event or capability in a frontend's definition MUST give that frontend every feature that needs it, with no other change.
- Prompt template branches on the agent name, such as `{% if AGENT == "pi" %}`, MUST become capability checks.
- Repo and user values live in config, not code.

Example: telemetry checks whether a frontend registers a `TaskStart` hook, not whether its name is `antigravity`.
When Antigravity adds the event to its definition, it gets session start telemetry.

## Enforcement

- `.github/AGENTS.shared.md` carries this rule for every fai repo.
- A CI check fails on a new name comparison. See [ADR 0003](adr/0003-name-comparison-check.md).

## ADRs

An ADR records one decision that is hard to reverse and constrains work across repos.
Write an ADR only for such a decision. A choice inside one repo or one feature goes in its PR, not an ADR.

Each ADR is `adr/NNNN-<slug>.md` with the sections Status, Context, Decision and Consequences, in about 30 lines at most.
The list of ADRs is the [`adr/`](adr/) folder.
