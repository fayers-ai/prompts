// Steers a writer fork once when its context reaches a limit, to rewind its finished detours so a later fork_resume can start warm.
import type { Watchable } from "../../live-view.ts";
import { isLive, type Registry } from "../../registry.ts";

export const TRIM_STEER = "Your context is near the size where a resume starts cold from a summary. Before you reply, checkpoint rewind each finished test run, debug loop and large output to its outcome, keeping the worktree layout and any detail the next task needs.";

/** Steers the child of writer run `runId` with TRIM_STEER once an assistant turn's context reaches `limit` tokens, again on each later turn until the child accepts it, until the run ends. */
export function watchContext(registry: Registry, runId: string, child: Watchable & { steer(text: string): Promise<string | undefined> }, limit: number): void {
	let state: "waiting" | "steering" | "done" = "waiting";
	const offChild = child.watch((record) => {
		if (state !== "waiting" || record.type !== "message_end" || record.message?.role !== "assistant" || registry.get(runId)?.role !== "writer") return;
		const usage = record.message.usage ?? {};
		if ((usage.input ?? 0) + (usage.output ?? 0) + (usage.cacheRead ?? 0) + (usage.cacheWrite ?? 0) < limit) return;
		state = "steering";
		void child.steer(TRIM_STEER).then((refused) => (state = refused === undefined ? "done" : "waiting"), () => (state = "waiting"));
	});
	const offRun = registry.onChange((run) => {
		if (run.id !== runId || isLive(run)) return;
		offChild();
		offRun();
	});
}
