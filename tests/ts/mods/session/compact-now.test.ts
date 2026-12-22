import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { test } from "vitest";
import { loadMod } from "../../mod-helpers.ts";

/** A fake mods API that records each compaction and appended note. */
function fakeSession(plugin: string, percent: number) {
	const state = { now: 0, compactions: [] as unknown[], notes: [] as string[], prompts: [] as string[], compact: async (): Promise<{ skip?: string }> => ({}) };
	const $ = {
		clock: { now: async () => state.now },
		env: { get: async () => undefined },
		fs: { read: async (file: string) => fs.readFileSync(file, "utf8"), exists: async () => false },
		tool: { register: async () => {} },
		command: { register: async () => {} },
		config: { list: async () => [] },
		session: {
			root: async () => plugin,
			usage: async () => ({ context: { percent }, promptCache: {} }),
			compact: async (options: unknown) => (state.compactions.push(options), state.compact()),
			append: async ({ message }: { message: { content: { text: string }[] } }) => void state.notes.push(message.content[0].text),
		},
		prompt: { submit: async ({ text }: { text: string }) => void state.prompts.push(text) },
		ui: { invalidate: () => {}, toast: () => {} },
	};
	return { $, state };
}

test("compact_now compacts with its summary once the main turn ends, and a long session gets a note to compact", async () => {
	const mod = await loadMod("index.js");
	fs.writeFileSync(path.join(mod.plugin, "watchers.json"), JSON.stringify({ compactTurns: 2, compactMinutes: 60 }));
	const { $, state } = fakeSession(mod.plugin, 10);
	await Promise.all(mod.fire("session.start", $, {}));
	const [queued] = await Promise.all(mod.fire("tool.call", $, { tool: "mcp__fai__compact_now", instructions: "Goals: x" }));
	assert.match(queued.result, /runs when this turn ends/);
	assert.deepEqual(state.compactions, []);
	await Promise.all(mod.fire("turn.complete", $, { reason: "answer" }));
	assert.deepEqual(state.compactions, [{ instructions: "Goals: x" }]);
	assert.match(state.prompts.join(), /^Compaction finished\./);
	for (let turn = 0; turn < 3; turn++) await Promise.all(mod.fire("turn.complete", $, {}));
	assert.equal(state.notes.filter((note) => note.startsWith("[session] This session has run 2 turns")).length, 1);
});

test("a failed or vetoed compaction starts one turn with why, and not another until a compaction works or the user types", async () => {
	const mod = await loadMod("index.js");
	const { $, state } = fakeSession(mod.plugin, 10);
	const compactNow = async () => {
		await Promise.all(mod.fire("tool.call", $, { tool: "mcp__fai__compact_now", instructions: "Goals: x" }));
		await Promise.all(mod.fire("turn.complete", $, { reason: "answer" }));
	};
	state.compact = async () => {
		throw new Error("boom");
	};
	await compactNow();
	assert.deepEqual(state.prompts, ["Compaction failed: boom. Continue the task."]);
	state.compact = async () => ({ skip: "vetoed" });
	await compactNow();
	assert.equal(state.prompts.length, 1);
	assert.equal(state.notes.at(-1), "Compaction failed: vetoed. Continue the task.");
	await Promise.all(mod.fire("prompt.submit", $, { text: "try again", origin: { kind: "composer" } }));
	await compactNow();
	assert.equal(state.prompts.at(-1), "Compaction failed: vetoed. Continue the task.");
	assert.equal(state.prompts.length, 2);
});

test("no turn starts after compaction where the user interrupted, or another turn is already on its way", async () => {
	const mod = await loadMod("index.js");
	const { $, state } = fakeSession(mod.plugin, 10);
	const compactNow = async (between: () => unknown, reason = "answer") => {
		await Promise.all(mod.fire("tool.call", $, { tool: "mcp__fai__compact_now", instructions: "Goals: x" }));
		await between();
		await Promise.all(mod.fire("turn.complete", $, { reason }));
	};
	await compactNow(() => {}, "aborted");
	await compactNow(() => Promise.all(mod.fire("prompt.submit", $, { text: "also this", origin: { kind: "composer" } })));
	await compactNow(() => Promise.all(mod.fire("prompt.submit", $, { text: "done", turnId: "t", origin: { kind: "task-notification" } })));
	assert.match(state.prompts.splice(0).join(), /^Compaction finished\./);
	await compactNow(() => {
		state.compact = async () => {
			await Promise.all(mod.fire("turn.start", $, { turnId: "t" }));
			return {};
		};
	});
	assert.deepEqual(state.prompts, []);
	assert.equal(state.notes.filter((note) => note.startsWith("Compaction finished.")).length, 3);
});
