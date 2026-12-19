# 0007 uv-workspace monorepo

## Status

Accepted. The move starts only after ADR 0006 steps 1 to 4 are done.

## Context

Core, prompts, hooks and memory are four repos that change together. A change across them needs one PR per repo, merged in order. Prompts takes fai-core from PyPI. Prompts takes cline-hooks through a git source in `[tool.uv.sources]`, so CI tests against its `main`, not the commit under review. ADR 0006 step 4 moves code from hooks to prompts, which is a cross-repo move today.

## Decision

Move core, prompts, hooks and memory into one uv workspace in fayers-ai/prompts. Each package keeps its name, its commands and its own version under `packages/`. The workspace has one `uv.lock`. Packages depend on each other through `{ workspace = true }` sources. Release-please releases each package on its own tag. Move prompts into `packages/prompts` first, then core, then hooks, then memory. Archive the old repos with a pointer to the new home.

The full design is in [uv-workspace-monorepo.md](../uv-workspace-monorepo.md).

## Consequences

One PR can change several packages, and CI tests them together at that commit. Release tags change from `vX.Y.Z` to `<package>-vX.Y.Z`, so install and update must learn the new tags. Users with hooks or memory clones move to one clone, and `update` migrates their config. Issues and open PRs in hooks and memory move to prompts. Nothing else in Epic [#2872](https://github.com/fayers-ai/prompts/issues/2872) depends on this move.
