// Steers a warm fork once, at its 10th call, to call compact_now with scope inherited, when main's seeded context is large and the fork expects many more calls. Afterwards moves the context trim limit to the smaller context.
// Config: none. Uses the follow-up call estimate of forks/price.ts
import type { Watchable } from "../../live-view.ts";
import { followUpCalls } from "../price.ts";
import { rebaseTrim } from "./context-trim.ts";

export const INHERITED_CALL = 10;
export const INHERITED_TOKENS = 20_000;
export const INHERITED_STEER = "Your inherited context is large and you have many calls left. Call compact_now once, with scope inherited. Write the summary of the conversation you inherited. Keep your own work out of it.";

/** True when a fork that inherited `tokens` and writes or reads is worth compacting its inherited part at call `call`. */
export const worthCompacting = (call: number, tokens: number, writes: boolean) => call === INHERITED_CALL && tokens > INHERITED_TOKENS && followUpCalls(writes) - INHERITED_CALL >= INHERITED_CALL;

/** Watches the child of run `runId` and sends INHERITED_STEER at its INHERITED_CALL-th call when worth it, once accepted. After the steer, the next call with a smaller context rebases the trim limit. Returns true so a caller can use it in a sequence. */
export function watchInherited(runId: string, child: Watchable & { steer(text: string): Promise<string | undefined> }, inherited: number, writes: boolean): true {
	let calls = 0;
	let steeredAt: number | undefined;
	const refused = () => {
		steeredAt = -1;
	};
	child.watch((record) => {
		if (record.type !== "message_end" || record.message?.role !== "assistant") return;
		const usage = record.message.usage ?? {};
		const tokens = (usage.input ?? 0) + (usage.output ?? 0) + (usage.cacheRead ?? 0) + (usage.cacheWrite ?? 0);
		calls++;
		if (steeredAt !== undefined) {
			if (tokens >= steeredAt) return;
			rebaseTrim(runId, tokens);
			steeredAt = -1;
		} else if (worthCompacting(calls, inherited, writes)) {
			steeredAt = tokens;
			void child.steer(INHERITED_STEER).then((answer) => answer !== undefined && refused(), refused);
		}
	});
	return true;
}
