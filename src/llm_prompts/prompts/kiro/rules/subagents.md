---
inclusion: auto
name: subagents
description: How and when to spawn parallel Kiro subagents as a DAG pipeline
---

# Subagents

Kiro supports spawning parallel AI agents as a DAG pipeline via the `subagent` tool.

## When to use

- Parallel research across multiple topics or codebases
- Independent changes across unrelated modules or files
- Research -> Implement -> Review pipelines where stages have clear boundaries

## When NOT to use

- Simple sequential work that fits in one context
- Tasks requiring tight coordination between steps (e.g. changes that depend on each other's output)
- Small tasks - the overhead of spinning up agents isn't worth it

## Structuring the DAG

- Each stage should be a single, focused task - not a multi-step plan
- Only add `depends_on` for real data dependencies, not just ordering preference
- Use `{task}` in `prompt_template` to reference the overall task description
- Stages without `depends_on` run in parallel automatically

## Memory

- Subagents share the memory database and MAY write it only with `add_observations` and `vote`.
  Each searches for a duplicate first, tags provenance `observed` or `inferred` (`user` only for the user's goals or decisions its task states, in short own words),
  and names what it wrote in its report.
- Only main makes every other memory write, after a fresh read
- Instruct subagents to report decisions and why, gotchas and reusable how-tos they did not write, so main can persist them
- Include memory rules in the `prompt_template` so subagents follow the same conventions

## Role selection

- The default agent (`kiro_default` unless the user set another) for general-purpose work
- `kiro_planner` for breaking down complex problems into plans
