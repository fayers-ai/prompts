# fai design principles

Every fai repo follows these principles. A component is a frontend, model, host or any other kind listed in [ADR 0004](adr/0004-core-and-definition-kinds.md).

- Keep one source of truth. Define each component once in core.
- Write for people. A reader should be able to tell what a component supports from its definition.
- Program to an interface. Ask what a component can do, not what it is called. Keep repo and user values in config.

All five SOLID principles apply:

- **Single responsibility:** a definition describes a component. An engine uses it.
- **Open/closed:** add a component by adding a definition, without editing engines that use its interface.
- **Liskov substitution:** a subclass must work wherever its base class is expected.
- **Interface segregation:** each consumer depends only on the part of the interface it uses.
- **Dependency inversion:** engines depend on core interfaces, not concrete definitions.

## Accepted decisions

| Decision | Where to read it |
| --- | --- |
| Frontend files, derived capabilities and typed template checks replace `vars.json`. | [ADR 0001](adr/0001-frontend-classes.md) |
| Model selection uses providers and traits backed by evidence. | [ADR 0002](adr/0002-model-classes-and-traits.md) |
| A shared check prevents new name comparisons during migration. | [ADR 0003](adr/0003-name-comparison-check.md) |
| Engines discover every kind of component from a shared core package. | [ADR 0004](adr/0004-core-and-definition-kinds.md) |
| Overlays can add definitions or override inherited values. | [ADR 0005](adr/0005-overlays.md) |
| The Epic tracks the order of work, from core through hook plugins. | [ADR 0006](adr/0006-migration-and-tracking.md) |

Put one rule in `.github/AGENTS.shared.md` in fayers-ai/ci and sync it to the other repos:

> Follow the [fai design principles](https://github.com/fayers-ai/prompts/blob/main/docs/design/fai/README.md).
