// Steers a fork when its context reaches a limit, and again each trim step it grows after, to rewind its finished detours so a later fork_resume can start warm.
// Config: pi-context/forks.json in the pi agent directory, written by llm-prompts install: `trimStepTokens` from `trim_step_tokens` under `[tuning]` in config.toml
import type { Watchable } from "../../live-view.ts";
import { installedSetting } from "../../installed.ts";
import { isLive, type ForkMode, type Registry } from "../../registry.ts";

export const TRIM_STEER =
	"Your context is near the size where a resume starts cold from a summary. Now checkpoint rewind to the start of your earliest finished work (`user`, `fork:<name>` or the call before it), not just the last few calls, folding every finished test run, debug loop and large output since into its outcome. Keep the worktree layout and any detail the next task needs. If no work has finished yet, do not rewind to `user`: keep working. If checkpoint says the rewind costs more than it saves, keep working too: do not retry it or pass `force`.";

const contextTokens = (usage: { input?: number; output?: number; cacheRead?: number; cacheWrite?: number } = {}): number => (usage.input ?? 0) + (usage.output ?? 0) + (usage.cacheRead ?? 0) + (usage.cacheWrite ?? 0);

const rebases = new Map<string, (tokens: number) => void>();

/** Makes the trim limit of run `runId` its context of `tokens` plus a step, at least the configured limit, as after a compaction. Does nothing for a run not watched. */
export const rebaseTrim = (runId: string, tokens: number): void => rebases.get(runId)?.(tokens);

/** Steers the child of run `runId` with TRIM_STEER once an assistant turn's context reaches `limit` tokens, on each later turn until the child accepts it, then again once the context grows a trim step past the accepted steer's, until the run ends. A `base` of 0 (a cold fork, or no recorded context) means the first context measured is the baseline, so the first turn is not steered. The limit is at least `base` plus a step, `base` being the context the child started with, and a compaction by the child moves it (`rebaseTrim`, which the watch calls with the first context measured after the compaction). */
export function watchContext(registry: Registry, runId: string, child: Watchable & { steer(text: string): Promise<string | undefined> }, limit: number, base?: number): void {
	let steering = false;
	const step = () => installedSetting("trimStepTokens");
	let next = base === undefined ? limit : Math.max(limit, base + step());
	let measured = base !== 0;
	rebases.set(runId, (tokens) => {
		measured = true;
		next = Math.max(limit, tokens + step());
	});
	let compacted = false;
	const offChild = child.watch((record) => {
		if (record.type === "tool_execution_end" && record.toolName === "compact_now" && !record.isError) compacted = true;
		if (steering || record.type !== "message_end" || record.message?.role !== "assistant") return;
		const tokens = contextTokens(record.message.usage);
		if (compacted || !measured) {
			compacted = false;
			rebaseTrim(runId, tokens);
			return;
		}
		if (tokens < next) return;
		steering = true;
		void child
			.steer(TRIM_STEER)
			.then((refused) => {
				if (refused === undefined) next = tokens + step();
			}, () => undefined)
			.finally(() => {
				steering = false;
			});
	});
	const offRun = registry.onChange((run) => {
		if (run.id !== runId || isLive(run)) return;
		offChild();
		rebases.delete(runId);
		offRun();
	});
}

/** The context run `runId` starts with in `mode`: none for a cold fork, its own for a resume, its source fork's for a from-fork, else main's `mainTokens`. */
export function startContext(registry: Registry, runId: string, mode: ForkMode, mainTokens: number): number {
	if (mode === "cold") return 0;
	if (mode === "resume") return registry.get(runId)?.context ?? 0;
	if (mode === "from") return registry.all().filter((other) => other.name === registry.get(runId)?.from && other.id !== runId).at(-1)?.context ?? 0;
	return mainTokens;
}
