# Features

Settings go in `~/.config/llm-prompts/config.toml`. Run `llm-prompts update` after you edit it.

## Custom watchers

You can add your own watchers without code. A watcher sends each pi turn to a cheap model in the background and shows what it flags. Add a `[[watchers]]` table, with a `[[watchers.findings]]` table for each thing to flag. `name` is a name you choose for the finding, and `look_for` says what the watcher looks for:

```toml
[[watchers]]
name = "forgetting"
model = "<provider>/<id>"

[[watchers.findings]]
name = "forgot_instruction"
look_for = "the agent did something it was told not to."
```

See [Maintenance mode](reference.md#maintenance-mode).

## Memory watcher

In pi, the memory watcher lists the lasting preferences and facts a turn shows, and the lead saves them to memory. Turn it on with `watcher = true` and a `watcher_model` under `[memory]`. See [Maintenance mode](reference.md#maintenance-mode).

## Maintenance mode

The lead handles every PR watch, runs retrospectives and looks for fixes to the agent setup. In pi, it starts an investigation fork for each new kind of failed tool call. Turn it on with `enabled = true` under `[maintenance]`. See [Maintenance mode](reference.md#maintenance-mode).

## AFK mode

Run `/afk` in pi, or press ctrl+shift+y, before you leave a session. It approves every permission ask and lets more work run at once. `/back` turns it off. See [Review limit](reference.md#review-limit).

## Work limit

Each pi session works on at most 3 of your asks at once and queues the rest. Change it with `max_in_flight` under `[work]`. See [Work limit](reference.md#work-limit).

## Forks

A pi agent hands work to forks that run in parallel. A warm fork copies the session, so it starts with what the lead knows. A writer fork works in its own git worktree. See [Forks](pi.md#forks).

## Checkpoint rewind

A pi agent folds a finished detour, such as a test run or a large log, into a short summary, so its context stays small. See [Extensions](pi.md#extensions).

## No-yap mode

Say "use no-yap" and the agent tells you only what you must decide, answer or do. Turn it on for every session with `no_yap = true` under `[output]`. See [No-yap mode](reference.md#no-yap-mode).

## Per-directory settings

A `[projects."<path>".<table>]` table, such as `[projects."~/work".work]`, changes the work limit, review limit and code checks for one folder. See [Per-directory settings](reference.md#per-directory-settings).

## Overlays

An overlay is a Python package that adds your own rules, skills and agents on top of the core set. See [Overlays](reference.md#overlays).
