# 0010 Overlay overrides pin their upstream base and 3-way merge upstream changes

## Status

Proposed.

## Context

- [ADR 0009 (#3528)](https://github.com/fayers-ai/prompts/pull/3528) keeps local main a mirror of the update target, so user prompt changes live in an overlay.
- Today an overlay file with a core file's name replaces the whole file. Later upstream changes to it are silently hidden.
- The override's diff against upstream mixes the user's edit with upstream changes, so `contribute` cannot send it upstream.
- Whole-file replace (today) does not follow upstream or give a contribution.
- Jinja `block` overrides of a `core:` file follow upstream only outside the blocks.
- Find and replace rules break when the match text changes.
- Patch files are hard to edit by hand.
- A separate text package does not follow upstream.
- A whole-file override pinned to an upstream base and 3-way merged on update does both.

## Decision

Keep whole-file overrides and pin each one to the core file it was copied from. The overlay folder holds `overlay.lock` and a `.base/` copy of each pinned file. On update, fai 3-way merges the override, the base and the new core file. A clean merge moves the base. A conflict leaves the override unchanged and warns the user. `contribute` sends the diff from base to override as a PR. Existing overlays migrate by matching their files to a release.

## Consequences

- Overrides follow upstream and a user's edit becomes a PR with no extra work.
- Fai owns a lock file and base copies, and a merge can still conflict.
