# Live handoff

- MUST start an agent of the same kind in a new pane of the current tab, and send the handoff doc as its prompt.
  The prompt MUST tell it to use `pickup` and to confirm its understanding of the asks to this session at the address below.
- The prompt's FIRST LINE MUST be exactly `HANDOFF-ACK <id>` alone, above the doc's heading, naming this sending session, never the new one. The `pickup` instruction follows it, then the doc.
- MUST NOT close the old session until a reply containing `HANDOFF-ACK <id>` has arrived. Where the reply asks for more, MUST answer and wait for the next reply.
- On any failure, or if the reply never arrives, MUST keep the old session open and report to the user. MUST NOT resend a stalled prompt.
{% if has_command("herdr") %}

## Inside Herdr

{% if has(FrontendCapability.AGENT_MESSAGING) and has_tool_role(ToolRole.SEND_MESSAGE)
  and has_tool_role(ToolRole.LIST_AGENTS) %}
- MUST start the new session with `herdr agent start <new-name> --kind {{ frontend.cli().binary }} --pane <new-pane-id> -- --name <new-name>`, where `<new-pane-id>` is the new pane.
  Without `--name`, `{{ tool_name(ToolRole.LIST_AGENTS) }}` shows it unnamed and `{{ tool_name(ToolRole.SEND_MESSAGE) }}` cannot reach it - the herdr name is only a pane label.
- Address: this session's name from `{{ tool_name(ToolRole.LIST_AGENTS) }}` (`<name>`) and this pane's ID (`<id>`) from `herdr pane current --current`. MUST send the handoff with `{{ tool_name(ToolRole.SEND_MESSAGE) }}`, not `herdr agent prompt`.
  The new session replies with `{{ tool_name(ToolRole.SEND_MESSAGE) }}` to `<name>`.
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

## Start a visible session in its own app space

Use this where the user is to watch a new session, outside a handoff. The app sidebar lists the spaces in the herdr-core document `herdr-app`. A terminal with no space there stays hidden.

1. MUST start it with `hc run --bg --outlive-parent --no-notify --name <new-name> <agent> "<prompt>"`, with no `herdr.space` label.
2. MUST read the document with a `doc.get` request, `{"id":1,"method":"doc.get","params":{"name":"herdr-app"}}`, sent as a JSON line to `hc connect`. Its result is `{value, version}`.
3. MUST add one object to `value.spaces`:
   `{"id":"sp<32 hex>","name":"<space-name>","folder":"<cwd>",
   "tabs":[{"id":"tb<32 hex>","name":"<tab-name>","root":{"id":"<tab id>","type":"row",
   "children":[{"id":"p<32 hex>","type":"block","content":{"terminal":"<terminal id>"}}]}}]}`.
   Each `id` is new and unique. The root `id` repeats the tab `id`. `<terminal id>` is `address` from `hc get <new-name>`. Keep every other space as read.
4. MUST write it with `{"id":2,"method":"doc.set","params":{"name":"herdr-app","value":<whole document>,"version":<version from step 2>}}`. The result is the new version.
5. Where `doc.set` is refused for a stale version, MUST repeat from step 2. MUST NOT overwrite a space you did not read.
6. MUST confirm with a fresh `doc.get` that the space is there, then tell the user its name.
{% endif %}
