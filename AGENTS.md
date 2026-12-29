# Agent instructions

Rules for changing this repo. The README and `docs/` are for users.
Rules shared by every repo, such as commits, PRs and Copilot review, are in [.github/AGENTS.shared.md](.github/AGENTS.shared.md).
MUST read the [fai design principles](docs/design/fai/README.md) and the [ADRs](docs/design/fai/adr) that apply before changing code.

## Build and test

- `uv sync` installs the dev environment, with the `cline-hooks` package (the `fai-hooks` tool) from GitHub (`[tool.uv.sources]` in `pyproject.toml`).
- `just` runs the lint, the static checks and only the tests a change can affect. It needs just 1.47.1 or newer.
- Python tests come from pytest-testmon plus `tests/affect/affected.py`, which maps prompt, data and template files to their tests. `vitest --changed` picks the TS tests. A change to a shared test helper, `pyproject.toml`, the `justfile` or config runs every test. The first run in a checkout builds the testmon database and runs all the tests.
- `just all` runs everything, as CI does. Run `just` before every push.
- A bare `just` and the heavy recipes, such as `just test`, wait for a free run slot, so runs from several sessions queue. `LLM_PROMPTS_RUN_SLOTS` sets the slot count, one per 8 cores by default.
- `just uat-pi` is the pi user acceptance flow. It installs llm-prompts for pi into a temporary home and launches pi against a stub model server, so it spends no model tokens. It checks that the installed rules, skills and extensions reach the model request. CI runs it as a step of the `uat` job. A new user-visible pi feature SHOULD add its check to `tests/uat/pi_core.py`. `just uat-claude` is the same flow for Claude Code (`tests/uat/claude_core.py`). Both share the stub model server in `tests/uat/common.py`.
- `just uat-frontend` installs llm-prompts for a new-frontend copy of pi, and for pi, into temporary homes, then launches pi with the copy's home against the stub model server. It checks that the copy got the shared rules and skills with no prompt source that names it (`tests/uat/frontend/copy_core.py`). CI runs it as a step of the `uat` job.
- Before adding a setting, MUST read `SETTINGS` in `src/llm_prompts/config/settings.py` and reuse or extend a setting that covers the need. `tests/defaults/test_no_duplicate_settings.py` fails on a new setting about repos, projects or owners that it does not list with its one fact.
- A test MUST catch a real bug no other test or check catches. A fix needs no test where only a test the testing rule says to delete could cover it. Wording changes in `src/llm_prompts/prompts/` need no test.

## Tool names

- The tools are `fai-prompts`, `fai-hooks` and `fai-memory`. Name them so in commands, tool output prefixes, messages and docs.
- Do not write `llm-prompts <command>`, or `cline-hook` for the tool, or `mcp-memory <command>` in new text.
- Package, module, entry-point group, config directory, `[tool.uv.sources]` key and memory MCP key names keep the old spelling.
- `tests/defaults/test_tool_names.py` fails on an old name outside its `_ALLOWED` list. Remove a file from the list once it has no old name left. Files synced from the CI repo are skipped.

## Prompt sources

Rules, skills, workflows and agents live under `src/llm_prompts/prompts/`.

- Every line under `src/llm_prompts/prompts/` MUST hold for any repo, tool and user. Put anything specific in memory.
- A new feature an agent can use, such as a CLI command, flag, tool or setting, MUST ship with rule or skill text that says when to use it.
- Every change, prompts and code alike, MUST work for any git provider, review workflow and issue tracker. It MUST NOT over-fit to GitHub or one user's workflow. Put repo- or user-specific values in settings or memory.
- A feature that serves only the fai repos' own dev workflow MUST NOT ship in llm-prompts, even behind a setting that makes it look generic. Settings and memory hold values for a feature that serves any repo. Put a fai-only need in the fai repos' CI or tooling.
- `tests/defaults/test_generic_defaults.py` fails on a fai repo name, a fai-only `llm-prompts` skill part, `origin/main` or a file only the fai CI repo holds, such as `shared-files.json`, in prompts, guards and config, and on a setting default that names the fai repos. Scope the line to the fai repos through config, else allowlist it there with its reason.
- `tests/test_prompt_sizes.py` enforces a size budget per file. The auto-reinstall hook also blocks a write that pushes a file over its budget. Compress the wording. Do not split the file or raise the budget.
- A `no_long_lines` block names a prose line over the length limit: wrap it.
- A `no_lazy_continuations` block names a column-0 line right after a list item: indent it under the item.
- A `prompt_lint` block names lines that break a wording rule (banned word, non-ascii, semicolon, hedge, stock AI word, staged opener, sentence over `MAX_SENTENCE_WORDS` in `size/prompt_lint.py`, a sentence repeated in another file): reword them. Wrapped lines join into one sentence. Code spans, double-quoted text and fenced code are skipped. `_COPY_GROUPS` in `size/guard.py` lists the files that may share sentences.
- Shared files are Jinja2 templates. The render context holds `AGENT` and `FEATURES`, the tools, commands and features that the pi extension and fai mod headers declare. `has_fai_tool("work")`, `has_fai_command("/afk")` and `has_fai_feature("guards")` read `FEATURES`. `has_tool_role(ToolRole.X)` and `tool_name(ToolRole.X)` read the frontend's native tools first, then its fai tools. `tool_name` fails on a missing role, so guard it with `has_tool_role`. `has(FrontendCapability.X)` reads the frontend definition, `has_command("herdr")` checks PATH at install time, `env_set("NAME")` checks the process env or the Claude settings env block at install time, `repo_url("mcp-memory")`, `ci_url()` and `ci_repo` give repo URLs and the CI repo's `owner/name` from `repos.json`, `shipped()` lists the tools this setup ships, `setting("design.adr_review")` reads a `config.toml` setting from `config/settings.py` `SETTINGS` at install time, and `{{SKILL_DIR}}` is the absolute path of a skill's installed directory. `extends`, `include` and `import` load files by path under the prompt roots, overlays first. A name starting with `core:` loads from core only, so an overlay file can extend the core file it overrides. Put each block tag on its own line. `check` fails a template with invalid syntax.
- The condition that gates prompt text MUST name the thing the text depends on, not a trait that only correlates with it. A line about a tool is gated on that tool's capability, not on a role or a frontend name.
  Prefer, in order: a capability of the thing the text uses, an install-time check of it (`has_command`, `env_set`, `setting`), then a broader capability the text really needs. Never `AGENT ==`.
  A capability MUST be true for each frontend that can do the thing and false for each that cannot, read from the frontend definition, not a name list.
  Fit test: where a new frontend with the feature but no other trait would need a template edit, the condition is wrong.
  Where no capability matches, add one named for the feature, not for the first agent that has it. Do not reuse a nearby capability, as one true only for the same frontends today is a proxy.
  A PR that gates text on a capability states in one line why the text depends on it.
- Each pi extension file starts with a `//` header naming its commands, config and env vars. `fai-prompts dev check` validates the headers.
- A pi extension MUST NOT add a per-request message through the `context` hook, as an unsaved message breaks the prompt cache on every turn. `tests/ts/guards/request-prefix.test.ts` enforces this.

### Frontmatter

- `paths: <glob list>` loads a rule when the agent touches a matching file. A frontend with no rule frontmatter dialect always loads it.
- Rule frontmatter uses generic keys, such as `paths`, `inclusion`, `install_paths` and `soft_paths`. The core rule frontmatter dialect of each frontend maps them to its native keys.
- `install_paths: <glob list>` replaces `paths` for a frontend whose session checks no condition but a path. Unlike `paths`, it may be combined with `load_when`, so a rule whose `load_when` kind only pi checks can stay out of an always-loaded file.
- `load_when: env:<NAME>` or `tool:<command>` loads a rule or skill only when the variable is set or the command is on PATH. A list needs every condition to hold. `has:<capability>` and `tool-role:<role>` hold where the frontend has that capability, or a tool for that role. `has:cross-author-delegates` holds where `cross_author_delegates()` does. `author-differs:<frontend>` holds where the two frontends reach no model of a shared author. `requires_env` and `requires_command` are deprecated aliases. Any other `requires_*` key fails the install.
- Pi checks `load_when` in the session, where `tool:` also matches a pi tool, for a rule with no roles or only `roles: lead`. Install always decides `has:`, `tool-role:` and `author-differs:`. With several conditions, install decides these and the `env:` and `tool:` ones, and the session checks the one left. Every other case is decided at install. Pi's session also checks `cwd:<dir>`, which holds when the working directory is `<dir>` (`~` expanded) or inside it, or `<dir>` is empty, and `ui:none`, which holds in a session with no UI (print or JSON mode) or with `PI_CONTEXT_HEADLESS=1` set. Other condition kinds go to `conditional-rules.json` for another extension to check.
- `roles:` (pi only) limits a rule to the roles in `_RULE_ROLES` in `install/__init__.py`. No `roles`, or `roles: all`, reaches every role.
- `audience: main` keeps a rule out of `AGENTS.delegate.md`. `audience: writer` also keeps it out of `AGENTS.reader.md`.
  `audience: team` keeps it out of `AGENTS.reader.md` only, so readers and writers, which cannot fork, skip it.
- `load_when: any:<condition>|<condition>` holds when any one member holds. Members are `env:`, `tool:`, `has:`, `tool-role:`, `author-differs:`, `cwd:` or `ui:none`. In a list, it is one item and the other items still must hold. Install decides an `any:` of only `env:`, `tool:`, `has:`, `tool-role:` and `author-differs:`. One with another kind counts as the one non-`env:`/`tool:` condition and is checked by pi in the session.
- A rule with `session_fallback: install` installs where the frontend cannot check its session condition. The default is to skip a core rule, and to install an overlay's rule.
- `load_when` cannot be combined with `paths`. It cannot be combined with `audience: writer` or `audience: team` unless every condition is `has:`, `tool-role:` or `author-differs:`. `audience` cannot be combined with `paths`. An unknown frontmatter value fails the install.
- A skill with `inject_at_start: true` in its `metadata` is injected as a `Startup block` at the start of a main session.
- A skill with `main_only: true` in its `metadata` is left out of the skills list of a pi cold worker or stub delegate.
- `read_when: tool:<command>` (one item or a list, like `load_when`) on a skill means running `<command>` needs the skill read first. Install writes `skill-commands.json` into each agent's skills directory, mapping each such command to `{"skill": <name>, "block": <bool>}` entries. `block` is true where the skill's `metadata` sets `block_command: true`.
- `extra_variants: <model>-<effort>, ...` on an agent source adds to `generate_variants`. Install keeps only the tokens whose model the frontend can serve.
- An agent source with `rules` gets only those rules, and `omitClaudeMd: true` gets none.

## Pull requests

- `contribute` uses `gh`, else `GH_TOKEN`, `GITHUB_TOKEN` or git's github.com credential. Without push access, fork first: rename `origin` to `upstream` and add your fork as `origin`.

## Benchmark scenarios

- A PR that changes agent behaviour SHOULD add a scenario that proves the change, when the benchmark cost is acceptable.
- A PR that adds or changes a scenario MUST hold a `## Benchmark results` section with the run report. The `Benchmark results` check fails without it. Editing the body re-runs the check.
- Copy an existing file in `src/llm_prompts/benchmark/scenarios/`. Add a new topic folder there only where the folder limit blocks a flat file. `src/llm_prompts/benchmark/types.py` defines the fields, and `src/llm_prompts/benchmark/scenarios/checks/` the check kinds.
