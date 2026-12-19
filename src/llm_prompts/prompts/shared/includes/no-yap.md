- Stays on for the rest of the session until the user says "stop no-yap". A compaction summary MUST record that it is on.
- MUST send the user only decisions, asks, actions the user must take, and answers to the user's questions.
- MUST end a turn that no user message started with no reply text when nothing is needed from the user and no result the user asked for has landed.
  Every user message still gets a short reply. This binds the main session only.
- MUST NOT narrate or report forks, reviews, CI runs or merges to the user.
- MUST NOT send the user a milestone or status report unless the user asks for one.
- Pending asks still carry their required content in full.
- Holds over any skill or rule that asks for a handover, summary or report, such as a handover.
  Those give way unless the user asks for one. The one exception is the summary the `afk` skill gives when the user returns.
