import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { test } from "node:test";
import { loadMod } from "../../mod-helpers.ts";

/** A fake mods API that records each compaction and appended note. */
function fakeSession(plugin: string, percent: number) {
	const state = { now: 0, compactions: [] as unknown[], notes: [] as string[] };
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
			compact: async (options: unknown) => void state.compactions.push(options),
			append: async ({ message }: { message: { content: { text: string }[] } }) => void state.notes.push(message.content[0].text),
		},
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
	await Promise.all(mod.fire("turn.complete", $, {}));
	assert.deepEqual(state.compactions, [{ instructions: "Goals: x" }]);
	assert.match(state.notes.at(-1)!, /^Compaction finished\./);
	for (let turn = 0; turn < 3; turn++) await Promise.all(mod.fire("turn.complete", $, {}));
	assert.equal(state.notes.filter((note) => note.startsWith("[session] This session has run 2 turns")).length, 1);
});
