# fai design principles

Every fai repo follows these principles. A component is a frontend, model, host or any other kind listed in [ADR 0004](adr/0004-core-and-definition-kinds.md).

- Keep a single source of truth. Where a fact could live in one place or several, it lives in one place. This holds for all of fai. Define each component once in core.
- Write for people. A reader should be able to tell what a component supports from its definition.
- Program to an interface. Ask what a component can do, not what it is called. Keep repo and user values in config.
- Deterministic first. Tooling (hooks, extensions, CLIs, workflows) does every step that needs no
  judgment, so models only reason and handle ambiguity. Code gives the same result every time, and a
  model call costs tokens and can vary.

All five SOLID principles apply:

- **Single responsibility:** a definition describes a component. An engine uses it.
- **Open/closed:** add a component by adding a definition, without editing engines that use its interface.
- **Liskov substitution:** a subclass must work wherever its base class is expected.
- **Interface segregation:** each consumer depends only on the part of the interface it uses.
- **Dependency inversion:** engines depend on core interfaces, not concrete definitions.

Each decision is recorded in the [adr/](adr/) folder.

Put one rule in `.github/AGENTS.shared.md` in fayers-ai/ci and sync it to the other repos:

> Follow the [fai design principles](https://github.com/fayers-ai/prompts/blob/main/docs/design/fai/README.md).
