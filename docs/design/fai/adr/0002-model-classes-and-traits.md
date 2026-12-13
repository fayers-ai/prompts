# 0002 Models, providers and traits

## Status

Accepted

## Context

Model selection needs to account for what a model can do and where it performs well or poorly.

## Decision

Give each model one file in core and a provider. Model classes inherit capabilities and traits. For example, opus inherits from frontier, and opus 5.5 inherits from opus.

Keep traits few and broad. Add a trait only if code acts on it and a benchmark scenario or a retrospective finding backs it. Check that no existing trait covers the behaviour first.

## Consequences

Code acts on model capabilities and traits rather than names. An antagonistic review uses a different provider from the one that produced the work.
