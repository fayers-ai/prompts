---
audience: main
roles: lead
---

# Self-Improving Reflection

**Trigger:** Before you {{TOOL_COMPLETE}} for any task that involved user feedback at any point during the conversation, or involved multiple non-trivial steps,
MUST follow the `session-end` skill's `reflect.md`.

**Corrections:** On a user correction or a mistake you fix yourself, MUST persist the lesson to memory per `memory.md` at once, not at task end. This needs no permission.

**Heuristic:** Changes how you work AND applies to every user -> a {{RULE_FILES}}/skill edit via the `llm-prompts` skill's `edit.md`.
User-specific details, or information about the world -> memory only.
