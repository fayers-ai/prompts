# 0003 Check names in Python and templates

## Status

Accepted

## Context

Existing code branches on component names. Today an unknown template variable silently renders as `{{NAME}}`. Rendering a single frontend also leaves other branches untested.

## Decision

A shared fayers-ai/ci workflow runs a Python AST check and a Jinja AST lint in prompts, hooks, memory and core. The check discovers every definition name from core, including overlays. It never hardcodes names. It rejects branching on component names outside their own definitions.

The prompts `check` command runs the Jinja lint. It inspects every branch, including inactive ones. Unknown core enum members and `AGENT` name checks such as `AGENT == "pi"` fail the lint.

## Consequences

Land the check before migration. Record existing name comparisons as a count per file. A higher count fails. A lower count also fails until the same change lowers the allowlist. Counts cannot be raised to admit new comparisons.
