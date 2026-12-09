// Steers a fork when its context reaches a limit, and again each TRIM_STEP_TOKENS it grows after, to rewind its finished detours so a later fork_resume can start warm.
// Config: pi-context/forks.json in the pi agent directory, written by llm-prompts install: `trimStepTokens` from `trim_step_tokens` under `[tuning]` in config.toml (default 20000)
import type { Watchable } from "../../live-view.ts";
import { installedOr } from "../../installed.ts";
import { isLive, type Registry } from "../../registry.ts";

export const TRIM_STEER =
	"Your context is near the size where a resume starts cold from a summary. Now checkpoint rewind to the start of your earliest finished work (`user`, `fork:<name>` or the call before it), not just the last few calls, folding every finished test run, debug loop and large output since into its outcome. Keep the worktree layout and any detail the next task needs.";
export const TRIM_STEP_TOKENS = 20_000;

/** Steers the child of run `runId` with TRIM_STEER once an assistant turn's context reaches `limit` tokens, on each later turn until the child accepts it, then again once the context grows TRIM_STEP_TOKENS past the accepted steer's, until the run ends. */
export function watchContext(registry: Registry, runId: string, child: Watchable & { steer(text: string): Promise<string | undefined> }, limit: number): void {
	let steering = false;
	let next = limit;
	const offChild = child.watch((record) => {
		if (steering || record.type !== "message_end" || record.message?.role !== "assistant") return;
		const usage = record.message.usage ?? {};
		const tokens = (usage.input ?? 0) + (usage.output ?? 0) + (usage.cacheRead ?? 0) + (usage.cacheWrite ?? 0);
		if (tokens < next) return;
		steering = true;
		void child
			.steer(TRIM_STEER)
			.then((refused) => {
				if (refused === undefined) next = tokens + installedOr("trimStepTokens", TRIM_STEP_TOKENS);
			}, () => undefined)
			.finally(() => {
				steering = false;
			});
	});
	const offRun = registry.onChange((run) => {
		if (run.id !== runId || isLive(run)) return;
		offChild();
		offRun();
	});
}
