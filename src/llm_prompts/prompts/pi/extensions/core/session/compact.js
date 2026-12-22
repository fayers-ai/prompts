// Shared by the pi extension and the Claude Code mod: the compact_now texts and the long-session note. Keep it free of pi and Claude Code imports.

export const COMPACT_DESCRIPTION =
	"Compact this session's context once the turn ends. `instructions` is the summary that replaces the old context. It follows the context-window rule for summaries: goals, then open tasks, asks and decisions, naming each memory entity it names (an in-progress `task/`, or any other entity a later step writes) with the project of its last memory read or write, with each PR, issue, CI or merge state timed or left out, and each action it names marked done with its time, or pending.";
export const INSTRUCTIONS_DESCRIPTION =
	"Summary the compacted context is replaced by: goals, then open tasks, asks and decisions, naming each memory entity it names (an in-progress `task/`, or any other entity a later step writes) with the project of its last memory read or write, with each PR, issue, CI or merge state timed or left out, and each action it names marked done with its time, or pending.";
export const QUEUED_MESSAGE = "Compaction is queued and runs when this turn ends. End the turn now with no reply text.";
export const CONTINUE_PREFIX =
	"Compaction finished. Before acting, re-read each in-progress memory `task/` entity the summary names, in the memory project the summary names for it. Then continue the task from the summary. If nothing is open, ";
export const CONTINUE_MESSAGE = `${CONTINUE_PREFIX}end the turn with no reply text.`;
export const COMPACT_FAILED = "Compaction failed: ";
/** @param {string} reason */
export const failedMessage = (reason) => `${COMPACT_FAILED}${reason}. Continue the task.`;
export const LONG_SESSION = "[session] This session has run";

/**
 * The long-session note text. `held` names how much context the session holds, with a leading comma.
 * @param {number} turns
 * @param {number} minutes
 * @param {string} [held]
 */
export const noteText = (turns, minutes, held = "") =>
	`${LONG_SESSION} ${turns} turns over ${minutes} minutes since its start or last compaction${held}. Run compact_now at the next task boundary, and push more work to forks.`;
/** Part of the context window the note fires at, before the host compacts on its own. */
export const MAX_PERCENT = 75;

/**
 * The long-session note once a session passes a limit since its start or last compaction, else undefined.
 * Without compactTurns and compactMinutes the note is off.
 * @param {{ turns: number, minutes: number, percent?: number }} session
 * @param {{ compactTurns?: number, compactMinutes?: number }} limits
 */
export function sessionNote({ turns, minutes, percent }, { compactTurns, compactMinutes }) {
	if (typeof compactTurns !== "number" || typeof compactMinutes !== "number") return;
	if (turns < compactTurns && minutes < compactMinutes && (percent ?? 0) < MAX_PERCENT) return;
	const held = percent === undefined ? "" : `, and holds ${percent}% of its context window`;
	return noteText(turns, minutes, held);
}
