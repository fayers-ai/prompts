# Live handoff

- MUST start an agent of the same kind in a new pane of the current tab, and send the handoff doc as its prompt.
  The prompt MUST tell it to use `pickup` and to confirm its understanding of the asks to this session at the address below.
- The prompt's FIRST LINE MUST be exactly `HANDOFF-ACK <id>` alone, above the doc's heading, naming this sending session, never the new one. The `pickup` instruction follows it, then the doc.
- MUST NOT close the old session until a reply containing `HANDOFF-ACK <id>` has arrived. Where the reply asks for more, MUST answer and wait for the next reply.
- On any failure, or if the reply never arrives, MUST keep the old session open and report to the user. MUST NOT resend a stalled prompt.
{% if has_command("herdr") %}

## Inside Herdr

{% if has(FrontendCapability.AGENT_MESSAGING) %}
- MUST start the new session with `herdr agent start <new-name> --kind claude --pane <new-pane-id> -- --name <new-name>`, where `<new-pane-id>` is the new pane.
  Without `--name`, `ListAgents` shows it unnamed and `SendMessage` cannot reach it - the herdr name is only a pane label.
- Address: this session's name from `ListAgents` (`<name>`) and this pane's ID (`<id>`) from `herdr pane current --current`. MUST send the handoff with `SendMessage`, not `herdr agent prompt`.
  The new session replies with `SendMessage` to `<name>`.
{% else %}
- Address: this pane's ID (`<id>`) from `herdr pane current --current`. The new session replies with `herdr agent prompt <id>`, or through a subagent when it has no shell.
{% endif %}
- MUST confirm the new agent is running from `herdr agent get`, not from its own words.
- Once a reply containing `HANDOFF-ACK <id>` needs nothing more, MUST close only its own pane (`herdr pane close <id>`) as the last step, without asking the user,
  unless this session keeps running alongside the new one. MUST NOT close it where no ack arrived.
{% endif %}
{% if has_command("hc") %}

## Inside herdr-core

- Address: `<id>` is `$HC_TERMINAL_ID`. The new session replies with `hc send <id>`.
- MUST read `herdr.space` and `herdr.tab` from `.labels` in `hc get "$HC_TERMINAL_ID"`.
  MUST start the new session with `hc run --bg --outlive-parent --no-notify --name <new-name> --label herdr.space=<space> --label herdr.tab=<tab> <agent> "<prompt>"`.
  The labels open it as a split of this tab.
- MUST confirm from `hc get <new-name>` that it is `live` and `first_message.sent` is true, not from its own words. If false, MUST `hc read <new-name>` and report.
- Where this terminal has no `herdr.space` label, MUST omit both labels and tell the user to run `hc attach <new-name>` (Ctrl+\ detaches).
- Once a reply containing `HANDOFF-ACK <id>` needs nothing more, MUST end only this terminal (`hc kill $HC_TERMINAL_ID`) as the last step, without asking the user,
  unless this session keeps running alongside the new one. MUST NOT end it where no ack arrived.
{% endif %}
