# Reporting an issue

Feature requests and ideas: `{{SKILL_DIR}}/request.md`.

## Target repo

- MUST pick the repo where the faulty behaviour lives:
  - `fai-prompts` - rules, skills, workflows, agents, installer, `fai-prompts` CLI.
  - `cline-hooks` - hook plugins, hook-emitted blocks and notes.
  - `mcp-memory` - memory server, memory tools, memory CLI.
{% include "shared/includes/issue-repo.md" %}

## Draft

- Title: short, plain, no `type:` prefix.
- Body: a few short paragraphs. What happens literally, what was expected, how to reproduce if known.
- MUST carry exactly ONE ask. Several problems -> one issue each.
{% include "shared/includes/issue-draft-rules.md" %}

## Open

- MUST file it per the `file-issue` skill, as a bug.

## Already filed

- Where an open issue already covers the problem, MAY run `fai-prompts issue report -R OWNER/NAME --component C --flag KIND...` instead of a new issue.
  It sends an anonymous sighting count and sends nothing with telemetry off.
