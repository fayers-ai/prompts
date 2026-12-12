# 0002 Model classes and behaviour traits

## Status

Proposed

## Context

Code picks models and adjusts prompts by comparing model names.
Each new model then needs edits in every place that compares names.

## Decision

- Each model is a class. Classes inherit: frontier > opus > opus 5.5.
- Each model class has a provider.
- Code picks a model by its class, never by name.
- Code may also pick by provider. An antagonistic review uses a different provider from the work it reviews, because providers have different outlooks.
- A subclass inherits the traits of its parents and may override them.
- A model class declares behaviour traits.
- Code checks a trait, never a model name.

Behaviour examples:

- astra 6.2 is lazy. It often stops at hook warnings.
- opus 5.5 follows instructions well.
- opus 4.8 is verbose.

## Consequences

- Adding a model means adding one class.
