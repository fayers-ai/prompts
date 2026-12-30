# Pi

`fai-prompts install pi` writes to `$PI_CODING_AGENT_DIR`, else `~/.pi/agent`.

## What gets installed

- `AGENTS.md` with the lead's rules, and one file per rule under `rules/`.
- `AGENTS.delegate.md` and `AGENTS.reader.md`: the rules for delegates and for read-only delegates. `AGENTS.writer.md`: the writer-only rules.
- [cline-hooks](https://github.com/fayers-ai/hooks) as a pi extension, and the pi packages in `prompts/pi/settings.json`. Packages you add yourself are left alone.
- The memory servers in `mcp.json`, from `mcp-memory install pi`.
- The extensions in `src/llm_prompts/prompts/pi/extensions/`.
- The config files in `src/llm_prompts/prompts/pi/seed/`, copied only where absent, so they stay yours to edit.

The guard hooks (`CommitGuard`, `ShellRules`, `ShellGuardsPlugin`, `CommandRulesPlugin`, `CheckoutLockPlugin`, `ManagedFilesPlugin`) block risky commands on Pi and Claude Code. When one raises an error, it blocks the call and names the `cline-hook plugins --disable <Name>` command. `CommitGuard` blocks a push of HEAD during a rebase, merge, cherry-pick, revert or bisect. It blocks a push of a commit with nothing beyond the default branch to another remote branch that has commits beyond it. The same command run again right after goes through. It blocks a push to a remote on github.com, gitlab.com or bitbucket.org whose outgoing commits contain a listed name (see [reference.md](reference.md)), in their diff, merge diffs, messages or author and committer names and emails. A push with `--all`, `--branches`, `--mirror`, `--tags`, a `:` or a wildcard refspec scans every local branch or tag. A push with `--follow-tags` also scans every tag. The outgoing commits exclude those on the remote's tracking refs only where its push URLs, after `pushInsteadOf`, match its fetch URLs. Where git cannot list the outgoing commits, it blocks the push. It also blocks a gh call, on any host, where `gh` is a word and `create`, `edit`, `comment`, `review` or `api` is a word, and the shell line holds a listed name. Every `gh api` call counts. The scan covers the raw line, each shell-split and quote-split word, and their backslash-decoded forms. It also covers a name after other letters in a word with one leading `-`. It also covers every regular file that a suffix of a word names, such as a body file, template, attachment, release asset or `<` redirect. A heredoc body with no `$(` or backtick, or with a quoted delimiter, is skipped for file names. A file is read in chunks. A file that is not a regular file, such as a named pipe, is skipped. A regular file it cannot open or read blocks the call. A name list that cannot be read blocks with its path. Each list holds one name per line. Blank lines and `#` comments are skipped. A name matches case-blind as a whole word, as `rg -iwF` matches it. Without a list, nothing is checked. `ShellRules` blocks `docker compose down -v`, `docker volume rm`, `docker volume prune` and, with `own_repos_guard` on, `gh` writes to repos outside `work.own_repos` (see [reference.md](reference.md#own-repos)). `ShellGuardsPlugin` blocks a `git push` in a repo with a `push_block_markers` entry at or above its root, and a `git stash` that changes the stash list of a repo with linked worktrees. It also blocks a `gh` issue or PR body that holds a truncation marker, and the removal of a worktree that a Herdr workspace links. `CommandRulesPlugin` blocks `rm -f` and `rm --force`. `CheckoutLockPlugin` blocks a write to a file, or a git command that changes a working tree, while another session holds its lock. `ManagedFilesPlugin` blocks an edit to a file that fai-prompts installed, and names its source file. `src/llm_prompts/guards/` holds all six.

The seeded `pi-permission-system` config asks before `git push`, `gh pr` and `gh issue` writes, fai-prompts install, setup, update and uninstall, and edits to rule files. `git commit` never asks, so a commit message holding `push` or `-f` runs. `net-guard` is best effort and not a security boundary.

## Extensions

Each extension file starts with a header that says what it does and lists its config and env vars.

## Headless runs

- `pi --mode json "<prompt>"` runs the prompts, writes JSONL events to stdout, then exits. `ctx.hasUI` is false, so dialogs cannot reach a user.
- `pi --mode rpc` reads JSONL commands from stdin until shutdown. Send prompts with the `prompt` command. `ctx.hasUI` is true: each dialog emits an `extension_ui_request` and blocks until the client sends an `extension_ui_response` with the same `id`.
- A headless rpc client, which no user watches, sets `PI_CONTEXT_HEADLESS=1`. Rules with `load_when: ui:none` then load.
- Pi does not expand env vars in an `mcp.json` server `url`. To point runs that share one agent directory at their own memory server, remove `memory` from that directory's `mcp.json` and set `MCP_MEMORY_URL` per process. The `mcp-url-env` extension then registers `memory` at that URL.
