// Steers a warm fork once, at its 10th call, to call compact_now with scope inherited, when main's seeded context is large and the fork expects many more calls.
// Config: none. Uses the follow-up call estimate of forks/price.ts. The trim limit moves through watchContext after compact_now
import type { Watchable } from "../../live-view.ts";
import { followUpCalls } from "../price.ts";

export const INHERITED_CALL = 10;
export const INHERITED_TOKENS = 20_000;
export const INHERITED_STEER = "Your inherited context is large and you have many calls left. Call compact_now once, with scope inherited. Write the summary of the conversation you inherited. Keep your own work out of it.";

/** True when a fork that inherited `tokens` and writes or reads is worth compacting its inherited part at call `call`. */
export const worthCompacting = (call: number, tokens: number, writes: boolean) => call === INHERITED_CALL && tokens > INHERITED_TOKENS && followUpCalls(writes) - INHERITED_CALL >= INHERITED_CALL;

/** Watches `child` and sends INHERITED_STEER at its INHERITED_CALL-th call when worth it, once accepted. Returns true so a caller can use it in a sequence. */
export function watchInherited(child: Watchable & { steer(text: string): Promise<string | undefined> }, inherited: number, writes: boolean): true {
	let calls = 0;
	let steered = false;
	const refuse = () => {
		steered = false;
	};
	child.watch((record) => {
		if (record.type !== "message_end" || record.message?.role !== "assistant") return;
		calls++;
		if (steered || !worthCompacting(calls, inherited, writes)) return;
		steered = true;
		void child.steer(INHERITED_STEER).then((answer) => answer !== undefined && refuse(), refuse);
	});
	return true;
}
