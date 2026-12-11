# Reflect

1. **Always Reflect:** Before you {{TOOL_COMPLETE}}, synthesize all feedback from the conversation against the active {{RULE_FILES}}.
2. **Identify Active Rules:** List the specific {{RULE_FILES}} active during the task.
3. **Propose improvements, apply only what is permitted:** Write memory updates immediately.
   A lesson that changes how you work AND applies to every user -> a {{RULE_FILES}}/skill edit via the `llm-prompts` skill's `edit.md`.
   User-specific details, or information about the world -> memory only.
4. **Check for outstanding TODOs or side-requests** noted during the session. If any exist, mention them and suggest tackling them next.

**Constraint:** Do not offer reflection if no {{RULE_FILES}} were active, or the task was very simple with no feedback.
