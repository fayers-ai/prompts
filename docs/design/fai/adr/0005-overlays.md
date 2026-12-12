# 0005 Overlay definitions

## Status

Accepted

## Context

Users need private component types and local trait values without changing core.

## Decision

An overlay adds a definition by registering it under the same entry point group as core. To override a definition, subclass its core class and register the subclass under the same name. The overlay wins. Core's loader reads overlay entry points before core ones, so the result does not depend on entry point order. Two overlays that register the same name fail the load with an error. The subclass inherits everything it does not override.

## Consequences

An overlay can add a private code host or override a model trait. Engines use the resulting definition through the same interface.
