# uv-workspace monorepo

This design moves core, prompts, hooks and memory into one uv workspace in fayers-ai/prompts. The decision is [ADR 0007](adr/0007-uv-workspace-monorepo.md). The move is a later step of Epic [#2872](https://github.com/fayers-ai/prompts/issues/2872). It starts only after [ADR 0006](adr/0006-migration-and-tracking.md) steps 1 to 4 are done. Nothing else in the Epic depends on it.

## Packages

Each package keeps its distribution name, its commands and its own version. Renames are a separate change.

| Package | Home today | Directory after the move | Commands |
|---|---|---|---|
| fai-core | fayers-ai/core, planned in [ADR 0004](adr/0004-core-and-definition-kinds.md) | `packages/core` | none |
| cline-hooks | fayers-ai/hooks | `packages/hooks` | `fai-hooks`, `cline-hook` |
| llm-prompts | fayers-ai/prompts | `packages/prompts` | `fai-prompts`, `llm-prompts` |
| mcp-memory | fayers-ai/memory | `packages/memory` | `fai-memory`, `mcp-memory` |

The root `pyproject.toml` holds only the workspace:

```toml
[tool.uv.workspace]
members = ["packages/*"]
```

The root also holds the one `uv.lock`, the `justfile`, `.github/` and `docs/`.

## Dependencies

Core holds data and declarations only. It depends on no other fai package.

| Package | Runtime fai dependencies | Dev-only fai dependencies |
|---|---|---|
| fai-core | none | none |
| cline-hooks | fai-core | none |
| llm-prompts | fai-core, cline-hooks | none |
| mcp-memory | fai-core, cline-hooks | llm-prompts |

Today these links are git sources in `[tool.uv.sources]`. For example, llm-prompts pins `cline-hooks` to fayers-ai/hooks, and mcp-memory pins `llm-prompts` and `cline-hooks` in its dev group. After the move, each becomes a workspace source:

```toml
[tool.uv.sources]
cline-hooks = { workspace = true }
```

Entry points stay as they are. Hooks still finds the prompts and memory plugins through `cline_hooks` entry points, not through imports. Third-party dependencies, such as pydantic in hooks and memory, resolve to one version in the shared lock.

## Move order

Each step is one PR in prompts. Each move keeps the package's git history with `git filter-repo --to-subdirectory-filter` and a merge.

1. Move the prompts code into `packages/prompts`. Add the root workspace `pyproject.toml`. This step changes no package, but the prompts `source` path for installs moves to `packages/prompts`. A release of `install.sh` and `update` that use the new path must ship before this step.
2. Move core into `packages/core`. Core has no fai dependencies, so it is the first package moved in after prompts.
3. Move hooks into `packages/hooks`. Point prompts at core and hooks as workspace sources.
4. Move memory into `packages/memory`. Point it at core, hooks and prompts as workspace sources.
5. Make a final release of each old repo. Its README points to the new directory. Archive the repo.

Each step ends with the full test suite passing for every moved package. A step can wait between moves. The repos not yet moved keep their git sources until their turn.

## CI after the move

Today prompts runs `ci.yml`. It runs `just ci-checks`, then pytest in three shards with `just test-cov`, then a coverage combine and a size report on PRs. It uses the shared `setup` and `tested-tree` actions from fayers-ai/ci.

After the move:

- One `ci.yml` runs in prompts. A job matrix runs checks and tests per package.
- A PR runs the jobs of each changed package and of every package that depends on it. A change to core runs all four.
- Every job tests against the workspace at the PR commit, not against another repo's `main`.
- `tested-tree` keys its skip on the package directory and the lock, so an unchanged package skips.
- The size report and coverage run per package.
- `project-automation.yml` keeps its `up-to-date-paths` list, with each path under its package directory.
- The upgrade smoke test in fayers-ai/ci takes the package, not the repo, as its input.

## Releases after the move

Today `release-please-config.json` has one package `"."` with `include-component-in-tag: false`. Tags are `vX.Y.Z`. `release-dispatch.yml` sends a dispatch to fayers-ai/ci, and its `releases.yml` runs release-please over the repos in its `repos.json`.

After the move:

- `release-please-config.json` lists each directory under `packages/` as its own package, with its own component.
- `include-component-in-tag` is true, so tags are `<package>-vX.Y.Z`, for example `llm-prompts-v0.27.0`.
- Each package keeps its own changelog and version. Each still bumps its version in `uv.lock` as an extra file.
- A commit releases only the packages it touches. Conventional commit scopes do not choose the package. The changed paths do.
- `releases.yml` in fayers-ai/ci keeps prompts in its list and drops hooks and memory.

## Sync after the move

fayers-ai/ci `sync-shared-files.yml` pushes shared files to each repo in its list. These include `AGENTS.shared.md`, the review instructions, the PR template, the workflows and the `release-please-config.json` and `tool_paths.py` templates.

After the move:

- The sync targets drop hooks and memory. Prompts gets each shared file once, at the root.
- The per-package templates, such as `tool_paths.py`, are written once per package directory.
- The release-please template becomes the multi-package form above.
- `repos.json` in prompts lists one repo. Each tool entry keeps its package and command, and gains the directory of its package.

## What breaks for users and how to migrate

Today `install.sh` clones each tool into `~/.llm-prompts/<package>` at its newest `vX.Y.Z` tag, then runs `uv tool install` on the clone. `setup` and `update` clone missing tools from `$LLM_PROMPTS_REPO_BASE/<repo>.git`. The `[[tools]]` table in `config.toml` gives each tool a local `source` path.

| What breaks | Who it hits | Migration |
|---|---|---|
| The prompts `source` (the clone root) moves to `packages/prompts`. The root `pyproject.toml` holds only the workspace. | Every user, at `install.sh` and `update`. | Ship an `install.sh` and `update` that use the new path before step 1. `update` rewrites the `source`. |
| Tags change from `vX.Y.Z` to `<package>-vX.Y.Z`. | `install.sh` and `update`, which pick the highest `vX.Y.Z` tag. | Release `install.sh` and `update` that read both tag forms before the first package tag. |
| Hooks and memory clones stop getting releases. | Every user. | `update` rewrites the hooks and memory `source` to their directories in the prompts clone. It leaves the old clones in place and names them so the user can delete them. |
| A `source` that names a git URL for hooks or memory points to an archived repo. | Users who install from git URLs. | Add `subdirectory=packages/<name>` to the URL. `update` makes this change for the URLs it knows. |
| A mirror set by `LLM_PROMPTS_REPO_BASE` needs only prompts. | Users with a mirror. | Mirror prompts. The hooks and memory mirrors can go. |
| Issues and open PRs in hooks and memory move. | Contributors. | Transfer open issues to prompts. Rebase open PRs onto the new directory, or close them with a pointer. |
| Local clones of hooks and memory go stale. | Contributors. | Clone prompts. Work in the package directory. |
| Other projects that pin hooks or memory through git sources point to an archived repo. | Project owners. | Pin the package with `subdirectory = "packages/<name>"` on the prompts git URL, or install from a release. |

Commands, package names, config paths and entry points do not change. A user who runs the `update` that ships before step 1 needs no manual step.

## Rollback

Until step 5, the old repos still exist. A step can be reverted in prompts, and the old repo can release again. After step 5, unarchive the repo to roll back.
