import assert from "node:assert/strict";
import { test } from "node:test";
import { loadMod } from "../mod-helpers.ts";

/** A fake mods API whose clock and prompt cache the test moves, recording each timer and compaction. */
function fakeSession(percent: number) {
	const state = { now: 0, expiresAt: 300_000 as number | undefined, compactions: 0, timers: [] as { at: number; fn: () => unknown; cancelled: boolean }[] };
	const $ = {
		clock: {
			now: async () => state.now,
			after: (ms: number, fn: () => unknown) => {
				const timer = { at: state.now + ms, fn, cancelled: false };
				state.timers.push(timer);
				return { cancel: () => (timer.cancelled = true) };
			},
		},
		session: {
			usage: async () => ({ context: { percent }, promptCache: { isWarm: state.expiresAt !== undefined, expiresAt: state.expiresAt, ttl: "5m" } }),
			compact: async () => {
				state.compactions++;
				return {};
			},
		},
		ui: { toast: () => {} },
	};
	/** Moves the clock to the next live timer and runs it. */
	const fireNext = async () => {
		const timer = state.timers.filter((t) => !t.cancelled).sort((a, b) => a.at - b.at)[0];
		if (!timer) return false;
		timer.cancelled = true;
		state.now = timer.at;
		await timer.fn();
		return true;
	};
	return { $, state, fireNext };
}

const settle = (results: unknown[]) => Promise.all(results);

const main = {};
const sub = { agentId: "sub-1" };
for (const [name, percent, events, compactions] of [
	["an idle session with a full context compacts before its prompt cache expires", 60, [["turn.complete", main]], 1],
	["a session with little context does not compact", 10, [["turn.complete", main]], 0],
	["a session whose next turn is running does not compact", 60, [["turn.complete", main], ["turn.start", main]], 0],
	["a subagent turn that completes during the main turn does not compact", 60, [["turn.start", main], ["turn.start", sub], ["turn.complete", sub]], 0],
] as const) {
	test(name, async () => {
		const mod = await loadMod("idle-compact.js");
		const { $, state, fireNext } = fakeSession(percent);
		for (const [event, e] of events) await settle(mod.fire(event, $, e));
		while (await fireNext());
		assert.equal(state.compactions, compactions);
		assert.ok(state.now < 300_000);
	});
}
