---
audience: main
roles: lead
pi_load_when: cwd:{{ setting("maintenance.dir") }}
---

{% if setting("maintenance.enabled") %}
# Maintenance mode

{% if not has(FrontendCapability.ROLE_BUNDLES) and setting("maintenance.dir") %}
- This section applies only in a session whose working directory is `{{ setting("maintenance.dir") }}` or inside it. Elsewhere, MUST ignore it.
{% endif %}
- MUST handle every PR watch result: act on it, or fix the watch or rule that gave a wrong result.
- MUST run a retrospective at each task end and each compaction. Record each finding, and look for improvements to this agent setup (prompts, memory, hooks).
- MUST keep the local install current while this mode is on. Rely on auto-update where it works. Otherwise run `fai-prompts update` after each of your PRs merges.
{% if has(FrontendCapability.ROLE_BUNDLES) %}
  Then call `reload_now` where the change touches the running agent.
  MUST NOT ask the user to run `/reload` or `fai-prompts update`. Run the update and call `reload_now` yourself.
{% endif %}
- MUST NOT dismiss an agent setup problem. MAY open an issue without asking only in the user's own repos per the `verify-before-acting` rule,
  and MUST tell the user afterwards.
  This setup ships only
  {{ shipped() | join(", ") | wordwrap(120, wrapstring="\n  ") }}.
  Shipping a tool does not make its repo the user's own. A fix for any other tool goes to the user's own config or an overlay, never to these repos.
- MUST treat a warning from a setup or update command, such as `fai-update` or `fai-prompts update`, as an agent setup problem. Find its cause and file an issue about it.
  MUST flag a transcript where such a command ran with its warnings filtered out (`grep -v`, `| grep`, `| tail`), and start the same investigation. An agent must never hide a warning.
- A user complaint about this agent setup is an agent setup problem. Do not only record it as a memory observation.
  Create a `task/` entity for it in the project of the repo that owns the behaviour, and search that repo's issues for a duplicate.
  Where none exists, file an issue per the `file-issue` skill within the limit above, and MUST tell the user afterwards.
- MUST investigate odd delegate behaviour, such as a permission denial, a tool its role should not need, an edit outside its worktree, unexpected git state or an ignored instruction.
  Without waiting for the user, start an investigation delegate{% if has(FrontendCapability.ROLE_BUNDLES) %}, `work add` it
  (type research where it has no issue),{% endif %} and track it to a fix. The follow-up fix ask needs its own issue ref. Do not only relay it or steer the delegate.
{% if has(FrontendCapability.ROLE_BUNDLES) %}
- MUST investigate each new class of failed tool call the failure note lists, such as a codemode script error, an MCP validation failure or a harness error.
  Start an investigation fork, `work add` it (type research where it has no issue), and track it to a fix. The follow-up fix ask needs its own issue ref.
- MUST act on each failure the note marks not acted on, in your next call. `fork_steer` an owning fork or `work link` an owning ask to cover a class.
{% endif %}
{% endif %}
