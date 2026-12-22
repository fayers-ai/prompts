# Eagle Vision acceptance criteria

A node's only tests - write no others. Each criterion:

- MUST be a plain "if X, then Y" test of final behaviour and purpose, not mechanism.
- Mark concrete names "(e.g. ...)" until precise.
- MUST check one thing - split compound ones.
- MUST stand alone: name its subject (no bare "it"/"this"), define vague verbs, no filler or relative time ("now") - state the outcome.
- MUST NOT repeat another node's criterion or check log lines or other nodes.
- MUST NOT compare against a git ref, as the ref moves.
- SHOULD be 5-6 and MUST NOT exceed 8, and cover boundaries (empty, caps, paging).
- End-to-end nodes test user journeys with the real command and tools, sandboxed, no pushes or fakes. MUST NOT drop or weaken a real-tool test.
- Review each node alone, keep/change/drop per criterion, 4 per {% if has_tool_role(ToolRole.ASK_QUESTION) %}`{{ tool_name(ToolRole.ASK_QUESTION) }}`{% else %}question{% endif %}.
- Past ~20 nodes, MAY use one drafter then one checker per dir ({% if has_tool_role(ToolRole.WORKFLOW) %}{{ tool_name(ToolRole.WORKFLOW) }}, else {% endif %}Agents), ask only judgment calls, then one approval per dir.

## Plan shape

- First: `join`'s interface nodes (contract plus mock), helpers and a `test-fixtures` node all tests reuse.
- End-to-end and docs last. Smallest single-job nodes, shared and case-specific logic apart, parallel everywhere.
- Scope MUST NOT list files no criterion covers.
- Each node MUST leave Checks green, updating callers of changed signatures - red for later nodes is a plan defect.
- Each node MUST be self-contained for a fresh session, no reasoning or history.
- A criterion about repo-wide state MUST sit in a node that depends on every node that changes that state.
- Each node MUST carry its own tests. Only `test-fixtures` and end-to-end nodes MAY be test-only.
- Work that waits on other nodes MUST be a node, never a post-build step.
- Checks MUST re-run after each commit the post-build steps make.
- MUST NOT add a dependency only because two nodes edit one file. Give each node its own `<file>/<symbol>` scope entries instead. `join` warns where such a dependency delays a wave.
- Nodes that each change one whole-file value, such as a count, a sorted list or a size limit, MUST form one chain of dependencies, unless a merge driver set up before wave 1 merges that file.
