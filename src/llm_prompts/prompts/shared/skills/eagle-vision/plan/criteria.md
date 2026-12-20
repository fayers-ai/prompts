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
- Review each node alone, keep/change/drop per criterion, 4 per {{TOOL_ASK_QUESTION}}.
- Past ~20 nodes, MAY use one drafter then one checker per dir ({% if TOOL_WORKFLOW %}{{TOOL_WORKFLOW}}, else {% endif %}Agents), ask only judgment calls, then one approval per dir.

## Plan shape

- A criterion about repo-wide state MUST sit in a node that depends on every node that changes that state.
- Each node MUST carry its own tests. Only `test-fixtures` and end-to-end nodes MAY be test-only.
- Work that waits on other nodes MUST be a node, never a post-build step.
- Checks MUST re-run after each commit the post-build steps make.
- MUST NOT add a dependency only because two nodes edit one file. Give each node its own `<file>/<symbol>` scope entries instead. `join` warns where such a dependency delays a wave.
- Nodes that each change one whole-file value, such as a count, a sorted list or a size limit, MUST form one chain of dependencies, unless a merge driver set up before wave 1 merges that file.
