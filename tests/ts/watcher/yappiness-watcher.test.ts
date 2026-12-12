import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { describe, test } from "node:test";
import { watcherRegistry } from "../../../src/llm_prompts/prompts/pi/extensions/core/watcher/index.js";
import { loadExtension, makeEvents, tempDir, useEnv } from "../helpers.ts";

const FOUND = JSON.stringify({ yappy_reply: { quote: "First I listed the files, then I read each one.", confidence: 0.9 } });

async function load(verdict: string, block = false) {
	const agentDir = tempDir("yappiness-watcher");
	fs.mkdirSync(path.join(agentDir, "pi-context"), { recursive: true });
	fs.writeFileSync(path.join(agentDir, "pi-context", "forks.json"), JSON.stringify({ yappinessWatcher: true, yappinessWatcherModel: "cheap/small", yappinessWatcherBlock: block }));
	const prompts: string[] = [];
	const reply = { stopReason: "stop", content: [{ type: "text", text: verdict }], usage: { input: 10, output: 5, cost: { total: 0.01 } } };
	const modelRegistry = { find: (provider: string, id: string) => ({ provider, id }), streamSimple: (_model: unknown, context: { messages: { content: unknown }[] }) => (prompts.push(JSON.stringify(context.messages)), { result: async () => reply }) };
	const ext = await loadExtension("failure-watch", { agentDir, pi: { getSettings: () => ({}), events: makeEvents(), appendUsage: () => {} }, ctx: { modelRegistry } as any });
	const turn = async (text: string) => {
		await ext.fire("message_end", { message: { role: "user", content: "Rename the flag." } });
		await ext.fire("message_end", { message: { role: "assistant", content: [{ type: "text", text }] } });
		const settled = await ext.fire("agent_before_settle", { entries: [] }, ext.ctx);
		await new Promise((resolve) => setImmediate(resolve));
		return settled;
	};
	const note = () => (ext.pi.sentMessages.splice(0) as [{ content: string }][]).map(([message]) => message.content).join("\n") || undefined;
	return { turn, note, prompts };
}

describe("yappiness watcher", () => {
	useEnv({ PI_CONTEXT_CHILD: undefined, PI_CONTEXT_STATE_DIR: undefined });

	test("is a lead built-in watcher over each turn, off by default, that flags a yappy reply", () => {
		const find = (forks: Record<string, unknown>) => watcherRegistry((key) => forks[key]).find(({ name }) => name === "yappiness")!;
		const watcher = find({});
		assert.equal(watcher.label, "Yappiness watcher");
		assert.equal(watcher.scope, "lead");
		assert.equal(watcher.on, false);
		assert.equal(find({ yappinessWatcher: true }).on, true);
		assert.equal(watcher.trigger, "turn");
		assert.deepEqual(watcher.kinds.map(([key]) => key), ["yappy_reply"]);
		assert.deepEqual(watcher.settings, { model: "watcher.yappiness_model", budget: "watcher.yappiness_budget_usd" });
	});

	test("tells the lead about a reply the model flags as holding detail the user did not need", async () => {
		const { turn, note, prompts } = await load(FOUND);
		await turn("First I listed the files, then I read each one. The flag is renamed.");
		assert.match(note() ?? "", /yappy reply: "First I listed the files, then I read each one\."/);
		assert.match(prompts[0], /Rename the flag\./);
	});

	test("sends no note for a reply that holds only what the user needs", async () => {
		const { turn, note, prompts } = await load("{}");
		await turn("The flag is renamed.");
		assert.equal(prompts.length, 1);
		assert.equal(note(), undefined);
	});

	test("with blocking on, holds a flagged reply and hands the model the finding in the same turn", async () => {
		const { turn, note } = await load(FOUND, true);
		const settled = await turn("First I listed the files, then I read each one. The flag is renamed.");
		assert.equal(settled.continue, true);
		assert.match(settled.entries.at(-1).content, /yappy reply: "First I listed the files, then I read each one\."/);
		assert.equal(note(), undefined);
	});

	test("with blocking on, lets a clean reply settle", async () => {
		const { turn } = await load("{}", true);
		assert.equal((await turn("The flag is renamed."))?.continue, undefined);
	});

	test("with blocking off, settles at once and sends the note", async () => {
		const { turn, note } = await load(FOUND);
		assert.equal(await turn("First I listed the files, then I read each one."), undefined);
		assert.match(note() ?? "", /yappy reply/);
	});
});
