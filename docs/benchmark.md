# Benchmark

`fai-prompts dev benchmark` runs claude and pi agents through scenarios on two llm-prompts refs, and reports changes in task success, peak context and cost.

```bash
fai-prompts dev benchmark --level light
fai-prompts dev benchmark --help   # every option and its default
```

Run it from an llm-prompts checkout. A ref is a commit, a branch or `:worktree`. Side A defaults to the newest stable `vX.Y.Z` release tag, or `origin/main` without one or with `--feature` or `--b-drop`. `--b-drop all` leaves every shared rule out of side B, to measure what the whole rule set costs. `--b-drop <rule>` without `--scenario` runs only the scenarios whose `covers` names that rule, plus the base scenarios they extend, and the report gives an ablation verdict for it. Side B defaults to `HEAD`, the committed tree. Pass `--b :worktree` to run uncommitted and untracked files too. Each run has its own memory server and config, so yours are never touched. Runs need `sandbox-exec` (macOS) or `bwrap` (Linux), unless `--no-os-sandbox` is given.

With `--absolute`, only ref B runs. The gate checks each scenario's pass rate against `--min-pass-rate`, a fraction above 0 and at most 1 (default 1). Without `--repeats` each scenario runs once, so pass `--repeats` for a rate below 1 to differ from 1. A failed budget check counts as a failure. Prompt size is not compared.

## Exit codes

- `0`: no regression.
- `1`: a regression, or in an `--absolute` run a pass rate below the minimum.
- `2`: the run stopped, every run errored, or one side only had startup errors.

## Parallel runs

The runs of one side and agent share one agent setup. Their first turns start one at a time, each after the one before ends its first model call, until a call reads a warm prompt cache. A warm call reads from the cache and writes under half its prompt to it. The rest then run in parallel. They also run in parallel after 3 first turns, or 10 minutes after the first one started.

## Output

A run ends with a table comparing A and B per scenario and agent. The run folder under `~/.local/state/llm-prompts/benchmark/runs/` holds `results.jsonl` (one row per run), `report.md` and `report.json` (the comparison and gate result), and one folder per run with its agent log, trace, memory and workspace.

Each row in `results.jsonl` times how the agent started, in ms from the agent process start. `session_start_ms` is the agent's first output, `prompt_accepted_ms` is when the agent took the prompt, and `first_token_ms` is the first streamed reply. Claude Code streams whole messages, so its `first_token_ms` is its first reply message.

## Scenarios

Each scenario is a TOML file in `src/llm_prompts/benchmark/scenarios/` or in a topic folder such as `pushback/` there, with its workspace in `fixtures/`. The existing files show the format. `src/llm_prompts/benchmark/types.py` defines the fields and gate defaults, and `scenarios/checks/` the check kinds.
