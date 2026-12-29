# Reference

`fai-prompts --help` lists every command, and `fai-prompts <command> --help` lists its flags and defaults.

- `install` sets up a new agent. `update` applies changes to installed agents.
- `install` runs `setup` first. `--no-update` skips it.
- `update`, `install`, `setup` and the automatic update share one lock. A second run waits up to 120 seconds for the first to finish, then stops. Every other command except `update --check` also waits up to 120 seconds for a running update to finish, then stops, but does not hold the lock while it runs. `LLM_PROMPTS_UPDATE_LOCK_WAIT` sets that wait in seconds, and `0` stops at once. The hook that reinstalls an edited prompt file never waits.
- `update` stops before it installs when a pull or copy fails. A conflict in a copy leaves `main` as it is and prints the worktree to resolve it in.
- `uninstall` also removes the cline-hooks hooks and the mcp-memory server it added. It keeps the memory service unless `install` created it and no other agent uses it.

## What gets installed

| Kind | What it is | Where it goes |
|---|---|---|
| Rules | Always-read instructions | Kiro: one file each in `~/.kiro/steering/`. Claude Code: `~/.claude/rules/llm-prompts.md`. Others: one `AGENTS.md` |
| Skills | `SKILL.md` folders read before a kind of task | Symlinked, so edits show at once |
| Workflows | Step-by-step procedures | Pi only, as prompt templates |
| Agents | Subagent definitions | Claude Code and pi |
| Permissions | `allow`, `ask` and `deny` rules | Claude Code's `~/.claude/settings.json` |

- Permissions: `install` adds only the rules you do not have. A rule you remove is not added again. `uninstall` removes only the rules it added.
- Pi also gets extensions and seeded config. See [pi.md](pi.md).

## Config

Files live in the `llm-prompts` folder of `$XDG_CONFIG_HOME`, `$XDG_DATA_HOME`, `$XDG_STATE_HOME` and `$XDG_CACHE_HOME`, else of `~/.config`, `~/.local/share`, `~/.local/state` and `~/.cache`. `<config>` is the first of these. With `$LLM_PROMPTS_HOME` set, they live in `$LLM_PROMPTS_HOME/llm-prompts/{config,data,state,cache}`. With `--root DIR`, the default folders sit under `DIR`.

`fai-prompts update` moves each tool's files from `~/.local/share/llm-prompts/<tool>/{config,data,state,cache}` into its current folders. A file already in the current folder stays, and so does its old copy. SQLite databases, and folders holding one, stay. `mcp-memory utils migrate-db` moves the memory database from there, unless the current memory database already exists. A failed move makes the update exit non-zero. Nothing moves with `$LLM_PROMPTS_HOME` or `--root`.

`fai-prompts settings get TABLE.KEY` prints a setting's value, else its default. `fai-prompts settings set TABLE.KEY=VALUE` writes one setting to the config file and keeps its other content. After a `set`, run `fai-prompts update` to apply it.

`fai-prompts settings --check` also lists files that llm-prompts, cline-hooks and mcp-memory left at their old paths, such as `~/.local/share/llm-prompts/<tool>/{config,data,state,cache}`. Nothing reads them. The command deletes none of them.

`<config>/internal-names.txt`, `<config>/internal-sources.txt` and each overlay's `internal-names.txt` list names that must not reach a public remote, one per line. A name in `internal-sources.txt` shorter than 4 characters is skipped. `CommitGuard` blocks a push or a gh call that sends one. See [pi.md](pi.md).

`<config>/config.toml` lists the tools `setup` installs:

```toml
[[tools]]
name = "llm-prompts"
source = "~/.llm-prompts/llm-prompts"
ref = "main"        # optional: follow a branch, tag or commit instead of releases
test = "just test"  # optional, local checkouts: run after update rebases local commits
extras = ["semantic"]  # optional: install the tool with these package extras
```

- `source` is a local path. `install.sh` clones each tool into `~/.llm-prompts/<name>` at its newest `vX.Y.Z` tag, and the starter config lists those clones. `setup` clones a listed clone that is missing. Both clone from `$LLM_PROMPTS_REPO_BASE/<repo>.git` when it is set, else from `https://github.com/fayers-ai`.
- `setup` and `update` move a git URL source from an older config to a clone in `~/.llm-prompts/<name>` and point `source` at the clone. A clone of a source with a `ref`, or an `@ref` in its URL, checks out that ref, and `ref` keeps it following that branch, tag or commit.
- When a git URL source cannot move to a clone, `setup` and `update` stop and say how to fix it.
- A local path is installed as a copy. `update` keeps its local commits on top of the newest release.
  When some conflict with it, `update` saves `main` on a `llm-prompts/conflict-<sha>` branch, keeps only the commits that apply cleanly on `main` and prints how to reapply the rest.
  `update` stashes uncommitted edits and untracked files while it syncs and restores them after. When they would not apply on the synced main, main stays at its version with the edits in place, and `update` holds that source. Edits that change while it syncs stay in the stash, and `update` prints how to reapply them.
- `setup` and `update` stop while an installed copy has edits a reinstall would lose.
- When a source, a plugin or the tool env cannot update, `update` keeps it at its installed version and updates the rest. It then prints `Updated except:` with each cause and exits 3.
- When a reinstall leaves the tools unable to start or missing a script, `setup` and `update` put back the previous install. While they reinstall, the tool scripts, such as `cline-hook`, run that previous install. If an update is killed before it ends, run `llm-prompts-recover` to put it back.
- `test` runs after `update` changes a local main. A failure or a timeout only prints a warning with how to undo it.
- `fai-prompts settings --check` prints every key with its default and the telemetry install id.
- `fai-prompts settings --id` prints only the telemetry install id, for scripts. With no id yet, it prints nothing and exits 1.
- `fai-prompts settings` runs full screen in the terminal's own text and background colours and shows the settings as one list, with each `[[tools]]` and `[[plugins]]` entry on its own lines. Enter switches a true/false setting or edits a value. A list is written as a TOML array or as names split by commas or spaces. `a` adds an entry. `d` resets a value or removes an entry. shift+up and shift+down move an entry. ctrl+s reviews and saves.
- `fai-prompts settings` also shows and edits the settings of cline-hooks and mcp-memory, and saves each to that tool's own config file. A tool lists its settings through an `llm_prompts.settings` entry point named after it. That entry point returns `{"config_file": ..., "schema": ...}`, where `schema` is the JSON schema of its settings. A tool without one shows `<tool>: update it to show its settings`. It edits top-level booleans, numbers, strings and lists of those, with list items separated by commas or written as a TOML array. It shows a table or a field of several types as not editable here, and marks a file value its schema rejects as invalid.

### Automatic updates

At session start, llm-prompts runs `fai-prompts update` in the background when updates exist, and logs to `auto-update.log` in the data dir. The log names each held checkout, and a blocked run adds one line naming what blocked it and why, unless another update or update check is running. Only the latest blocked line stays. It syncs local commits and edits the way `fai-prompts update` does. It holds a local checkout a live session uses, but not one whose session works in a linked worktree of it, and a plugin checkout with unpushed commits or edits, at its installed version, and the others still update. The start-up note names each held source. A source whose update check failed stays at its installed version, and the others still update. A held tool reinstalls at its installed commit. A run that would fetch a held git dependency, or a held tool with no installed commit, keeps the tool env at its installed version. Reload the session when it finishes. Turn it off with:

```toml
[update]
auto = false
```

### Update channel

Updates follow the newest release by default. Set `channel = "lts"` under `[update]` to follow the rolling `lts` tag instead. Without that tag the checkout stays as it is. A source with its own `ref` ignores the channel.

```toml
[update]
channel = "lts"
```

### Own repos

`own_repos` lists the repos or projects where `own_repos_guard` lets agents write. Each entry is a plain text pattern with `*` globs. It is matched against the repo's remote string as written, in any remote form, including a local path. The default is an empty list:

```toml
[work]
own_repos = ["github.com/my-org/*", "*git.example.com*/pkg/Team*", "/srv/git/*"]
```

With `own_repos_guard` on (it is off by default) and `own_repos` not empty, the shell guard blocks a `gh issue` or `gh pr` write (create, comment, review, edit, close, reopen, merge, delete or lock), and a `gh api` POST or PATCH, aimed at a repo that no `own_repos` pattern matches. A write with no repo in it aims at the checkout it runs in, via its `origin` remote, and is blocked where that repo cannot be resolved. A `gh api graphql` mutation passes only where each node ID resolves to an own repo. A node ID may be a literal `-f` field, or a variable set by `id=$(gh api repos/OWNER/REPO/issues/N --jq .node_id)`. The guard runs on Pi and Claude Code. Set `own_repos_guard = true` under `[work]` to turn it on.

### Claude Code plugin skills in pi

Pi loads the skills of every Claude Code plugin enabled in `~/.claude/settings.json` (default on). Turn it off when a pi extension adds those skills only in the repos where they apply:

```toml
[session]
plugin_skills = false
```

### Claude Code settings

`update` sets `CLAUDE_CODE_ENABLE_TODO_TOOLS=1` in `~/.claude/settings.json` unless it is already set. Turn on Claude Code's experimental Code Mode the same way with:

```toml
[session]
code_mode = true
```

Run `fai-prompts update` after editing the file by hand. `fai-prompts settings` runs it for you.

### Plugins

`[[plugins]]` installs skills and agents from a git repo with a `skills/**/SKILL.md` layout:

```toml
[[plugins]]
name = "mattpocock-skills"
source = "https://github.com/mattpocock/skills.git"
ref = "main"                      # optional
skills = ["tdd", "code-review"]   # optional, default all
```

`update` resets each plugin in `<config>/plugin-sources/<name>` to its upstream tip. A plugin's `agents/` install for Claude Code and pi. Its `commands/`, `hooks/` and MCP or LSP servers are ignored. A built-in or overlay skill or agent wins over a plugin one with the same name.

A plugin with `command` instead of `source` installs the skill that `<command> --skill` prints, with `description` as its frontmatter when the output has none. `herdr`, `hc` and `herdr-app` are added this way when they are on PATH. Each session start reruns `--skill` for a binary that changed since, and installs a skill for a newly found one.

## Overlays

An overlay is a package that adds rules, skills and agents on top of the core set. [mcp-memory](https://github.com/fayers-ai/memory) is one. Register it under the `llm_prompts` entry point group:

```toml
[project.entry-points."llm_prompts"]
my-overlay = "my_package"
```

Prompts go in `<package>/prompts/`:

```
shared/rules/                 rules for all agents
shared/skills/                skills for all agents
shared/agents/                subagents for claude-code and pi
kiro/rules/                   kiro-only rules
claude-code/agents/           claude-code-only subagents
claude-code/permissions.json  rules for ~/.claude/settings.json
pi/settings.json              pi packages for ~/.pi/agent/settings.json
pi/extensions/                pi extensions
pi/seed/                      files copied into the pi agent dir only where absent
```

An overlay rule or workflow replaces the core one. Skill files add to the core skill. Agent frontmatter merges, `tools` are appended, and a non-blank body replaces core's. `pi/seed` JSON is deep merged over core, and other seed files replace it.

## Kiro

Kiro needs an agent config that points at the installed files:

```bash
fai-prompts install kiro --agent-config ~/.kiro/agents/my-agent.json
```

This adds the steering files and skills. When cline-hooks and mcp-memory are installed, it also adds the hooks, the memory server and auto-approval for the memory tools. To start from scratch, create the file with `{"name": "my-agent", "description": "My agent", "tools": ["*"]}` first.

## Development

Point `config.toml` at local checkouts, such as `source = "~/llm-prompts"`. `update` picks up prompt edits at once. See [CONTRIBUTING.md](../CONTRIBUTING.md).
