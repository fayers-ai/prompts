# 0012 Maintained and shared overlays

## Status

Proposed.

## Context

- Issue [#3399](https://github.com/fayers-ai/prompts/issues/3399) asks to ship fai's code as PyPI packages and keep the text parts in repos that people can edit.
- An overlay may live in git and be installed by other people. Its maintainer edits it. Consumers install it and do not.
- [ADR 0010 (#3608)](https://github.com/fayers-ai/prompts/pull/3608) sets the override, merge and
  base rules. [ADR 0009 (#3528)](https://github.com/fayers-ai/prompts/pull/3528) sets the user's own
  overlay folder.

## Decision

A `config.toml` setting lists the overlays the user maintains. It always includes the user's own overlay folder. Every other overlay is shared and read-only to the update.

- The update writes, merges and migrates only in maintained overlays. It commits there when the overlay is a git repo.
- A consumer's update never writes into a shared overlay. It renders the merge from the overlay's `overlay.lock` and `.base/` and warns on a conflict.
- Migration of a shared overlay is the maintainer's job. The update does not guess for a consumer.
  It shows a notice: reach out to the overlay's owner to convert it, or convert it yourself if you
  are the owner.
- Rejected: updating every overlay. A consumer's writes would be lost on the next overlay release.

## Consequences

- A consumer cannot fix a shared overlay's conflicts. The fix waits for its maintainer.
- Overlay owners need a migration guide.
- The setting name is open.
