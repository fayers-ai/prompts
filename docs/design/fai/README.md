# fai core principles

Agents and users read this page first. It holds normative rules only.
Every fai repo follows it. The hooks and memory repos link here.

## Capability-based design

The design follows SOLID, mainly the open-closed principle.

- Code adapts to the capabilities that a frontend, git host, tracker or model declares.
- Code MUST NOT branch on a frontend, host, tracker, repo, user or model name.
- A name comparison is allowed only inside that thing's own definition.
- Describing a new event or capability in a frontend's definition MUST give that frontend every feature that needs it, with no other change.
- Prompt template branches on the agent name, such as `{% if AGENT == "pi" %}`, MUST become capability checks.
- Repo and user values live in config, not code.

Example: telemetry checks whether a frontend registers a `TaskStart` hook, not whether its name is `antigravity`.
When Antigravity adds the event to its definition, it gets session start telemetry.

## Enforcement

- `.github/AGENTS.shared.md` carries this rule for every fai repo.
- A CI check fails on a new name comparison. See [ADR 0003](adr/0003-name-comparison-ratchet.md).

## ADRs

An ADR records one decision that is hard to reverse and constrains work across repos.
Write an ADR only for such a decision. A choice inside one repo or one feature goes in its PR, not an ADR.

Each ADR is `adr/NNNN-<slug>.md` with the sections Status, Context, Decision and Consequences, in about 30 lines at most.

- [0001 Frontend classes live in prompts, hooks discovers them](adr/0001-frontend-classes.md)
- [0002 Model classes and behaviour traits](adr/0002-model-classes-and-traits.md)
- [0003 Name comparison ratchet](adr/0003-name-comparison-ratchet.md)
