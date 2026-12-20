import type { Usage } from "@earendil-works/pi-ai";
import type { ExtensionContext, SessionEntry } from "@earendil-works/pi-coding-agent";
import type { Summarize } from "./settings.ts";

/** The summary of the session up to `entries`. Forks of the same snapshot share the call that is running. */
export function summaryCache(summarize: Summarize) {
	const summaries = new Map<string, Promise<string>>();
	return (ctx: ExtensionContext, entries: readonly SessionEntry[], onUsage: (usage: Usage) => void): Promise<string> => {
		const key = `${ctx.sessionManager.getHeader()?.id}:${entries.at(-1)?.id}`;
		const running = summaries.get(key) ?? summarize(ctx, entries, onUsage).finally(() => summaries.delete(key));
		summaries.set(key, running);
		return running;
	};
}

/** The lines that give a resumed fork the summary of its own session, marked as finished work so the task after them reads as the current one. */
export const pastSummary = (summary: string) => `Summary of your earlier tasks. They are finished and their results are already reported. Do not redo them or reply with their results again:\n${summary}${PAST_SUMMARY_END}`;
export const PAST_SUMMARY_END = "\n\nYour current task is the one below. Reply with its result only.\n\n";

/** The line that opens the summary a cold fork gets of the session it forks from. */
export const COLD_SUMMARY_HEAD = "Summary of the session you fork from:\n";
