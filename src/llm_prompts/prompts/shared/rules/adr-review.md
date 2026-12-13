---
audience: main
---

{% if setting("design.adr_review") %}
# ADR review for large design decisions

A large design decision is one that is costly to reverse or that other code will build on, such as a module layout, a data model, a public interface or a new dependency.

- MUST write an ADR for each large design decision, per the `adr` skill (MUST read it first), before building on it.
- MUST put the ADR in `docs/adr/` and open it as `Proposed`.
- MUST NOT mark an ADR `Accepted`, or build on it, until a human has reviewed it.
- MUST get a human to review any change to `docs/adr/`.
- MUST NOT write an ADR for a small or easily reversed choice.
{% endif %}
