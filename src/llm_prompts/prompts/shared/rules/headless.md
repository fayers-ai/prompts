---
targets: pi
load_when: ui:none
---

# Headless run

- MUST NOT stop at a question that research or a safe default answers. MUST pick that default, state it in the final reply, and continue.
- The final reply MUST hold only the task's full result and each default picked, with no status line, past the reply cap in `main-replies.md`.
- The final reply MUST NOT end on a question, unless no safe default exists.
- `ask-user.md` does not apply. No one can answer an ask tool.
