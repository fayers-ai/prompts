# 0002 Model classes and behaviour traits

## Status

Proposed

## Context

Code picks models and adjusts prompts by comparing model names.
Each new model then needs edits in every place that compares names.

## Decision

- Each model is a class with a tier: frontier, mid or small.
- Code picks a model by its class, never by name.
- A model class declares behaviour traits.
- Code checks a trait, never a model name.

Behaviour examples:

- astra 6.2 is lazy. It often stops at hook warnings.
- opus 5.5 follows instructions well.
- opus 4.8 is verbose.

## Consequences

- Adding a model means adding one class.
