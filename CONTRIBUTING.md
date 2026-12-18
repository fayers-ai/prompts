# Contributing

See the [org contributing guide](https://github.com/fayers-ai/.github/blob/main/CONTRIBUTING.md) for the licence, setup and the PR flow. [AGENTS.md](AGENTS.md) holds the rules for commits, PRs and prompt files.

## Review labels

Each PR needs a `review:*` label, which `fai-prompts contribute ready --tier` sets. Each tier is described in the [ci README](https://github.com/fayers-ai/ci#blocked-prs). The owner approves a PR by commenting `approved`.

## Filing issues

Set these fields on each issue you file, by the rules in the `file-issue` skill (`src/llm_prompts/prompts/shared/skills/file-issue/`):

- `Priority flags`
- `Est lines`
- `Effort flags`

Do not set a score, `Priority` or `Effort`. The issue-scoring workflow in [fayers-ai/ci](https://github.com/fayers-ai/ci) sets them. It adds the `needs-flags` label to an issue with empty flags.

## Prompt change checklist

A change under `src/llm_prompts/prompts/**` MUST follow the editing rules in the llm-prompts `edit` skill (`src/llm_prompts/prompts/shared/skills/llm-prompts/edit.md`).

Such a change MUST be checked against this checklist:

- It applies to any work, tool and user.
- No rule or skill already says it.
- It is a rule if it always applies. It is a skill if it is one process for one task.
- Anything a hook or script can check MUST be a hook or script, not a prompt line.
- It conflicts with no rule, skill or `.github/instructions` file.
- It is terse RFC 2119 bullets.
- A compression MUST keep every directive and condition, in its own commit.

A human MUST review the change when:

- It removes or weakens a MUST or MUST NOT. Strengthening one needs no review.
- It changes what an agent may do without asking, such as push, delete or change shared state.
- It adds a new MUST or rewrites one in an always-loaded rule.
- It changes rule precedence or which instructions an agent trusts.
- It alters the core architecture, such as a capability kind, a definition interface or how definitions load.

A fix, test, refactor, doc, CI change, config default or cross-repo copy is not a trigger on its own.
CI swaps `review:human` for `review:agent` once Copilot approves an owner PR whose head has a `local-review` success.

A change that greatly changes how agents work in every session MUST carry `review:maintainers`.
