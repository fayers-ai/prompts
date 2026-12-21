# 0009 Ship code on PyPI with text in the wheel plus a user overlay folder

## Status

Proposed.

## Context

- Issues [#3399](https://github.com/fayers-ai/prompts/issues/3399) and
  [#3398](https://github.com/fayers-ai/prompts/issues/3398) ask for code on PyPI, editable text kept
  apart, and updates that never leave a conflict branch.
- Today `install.sh` clones each tool, so one update path moves code and text. Local commits on main make updates conflict. Most users want an install that works.

| Option | Easy install | Local text edits | Update conflicts |
| --- | --- | --- | --- |
| Clone only (today) | Medium | Yes | Yes, in the clone |
| PyPI for code and text | High | No | None |
| PyPI for code, text in a clone | High | Yes | Only in text |
| PyPI for code, text in the wheel, user overlay | High | Yes | Only for overridden files |

## Decision

Publish the core and prompts packages to PyPI. Ship default text in the prompts wheel. Keep user edits in an overlay folder as whole-file overrides. The first three options are rejected.

- `overlay.lock` records each override's base, so update can warn when core changed. `contribute` sends an override upstream from a temporary clone at that base.
- Local main mirrors the update target. Update saves local commits to a branch and turns changed core files into overrides. Hooks and memory keep the clone install for now.

## Consequences

- Most users need no clone to install or update, and the replay code in `main_sync.py` can go.
- A core change to an overridden file leaves the override outdated until the user rebases it. Users who commit on main get a one-time branch.
- Follow-up: move hooks and memory to PyPI.
