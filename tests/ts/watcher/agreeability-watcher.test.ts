import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { describe, test } from "node:test";
import { recentReplies } from "../../../src/llm_prompts/prompts/pi/extensions/core/readers/index.js";
import { watcherRegistry } from "../../../src/llm_prompts/prompts/pi/extensions/core/watcher/index.js";
import { loadExtension, makeEvents, tempDir, useEnv } from "../helpers.ts";

const FOUND = JSON.stringify({ agreeable_run: { quote: "yes, do that", confidence: 0.9 } });

async function load({ afk = false } = {}) {
	const agentDir = tempDir("agreeability-watcher");
	fs.mkdirSync(path.join(agentDir, "pi-context", "afk"), { recursive: true });
	fs.writeFileSync(path.join(agentDir, "pi-context", "forks.json"), JSON.stringify({ agreeabilityWatcher: true, agreeabilityWatcherModel: "cheap/small" }));
	if (afk) fs.writeFileSync(path.join(agentDir, "pi-context", "afk", "session-id.pid"), String(process.pid));
	let calls = 0;
	const reply = { stopReason: "stop", content: [{ type: "text", text: FOUND }], usage: { input: 10, output: 5, cost: { total: 0.01 } } };
	const modelRegistry = { find: (provider: string, id: string) => ({ provider, id }), streamSimple: () => (calls++, { result: async () => reply }) };
	const ext = await loadExtension("failure-watch", { agentDir, pi: { getSettings: () => ({}), events: makeEvents(), appendUsage: () => {} }, ctx: { modelRegistry } as any });
	const turn = async () => {
		await ext.fire("message_end", { message: { role: "assistant", content: [{ type: "text", text: "I propose we cache the result." }] } });
		await ext.fire("message_end", { message: { role: "user", content: "yes, do that" } });
		await ext.fire("agent_before_settle", { entries: [] }, ext.ctx);
		await new Promise((resolve) => setImmediate(resolve));
	};
	const note = () => (ext.pi.sentMessages.splice(0) as [{ content: string }][]).map(([message]) => message.content).join("\n") || undefined;
	return { calls: () => calls, turn, note };
}

describe("agreeability watcher", () => {
	useEnv({ PI_CONTEXT_CHILD: undefined, PI_CONTEXT_STATE_DIR: undefined });

	test("is a lead built-in watcher over recent replies, off by default, quiet while AFK and waiting for a run of turns", () => {
		const find = (forks: Record<string, unknown>) => watcherRegistry((key) => forks[key]).find(({ name }) => name === "agreeability")!;
		const watcher = find({});
		assert.equal(watcher.label, "Agreeability watcher");
		assert.equal(watcher.scope, "lead");
		assert.equal(watcher.on, false);
		assert.equal(find({ agreeabilityWatcher: true }).on, true);
		assert.deepEqual(watcher.context, ["recent-replies"]);
		assert.deepEqual(watcher.kinds.map(([key]) => key), ["agreeable_run"]);
		assert.equal(watcher.afkQuiet, true);
		assert.equal(watcher.run, 3);
	});

	test("makes no call for a single plain approval", async () => {
		const { turn, calls, note } = await load();
		await turn();
		assert.equal(calls(), 0);
		assert.equal(note(), undefined);
	});

	test("asks the model once a run of user turns has passed, then waits for a new run after a finding", async () => {
		const { turn, calls, note } = await load();
		await turn();
		await turn();
		assert.equal(calls(), 0);
		await turn();
		assert.equal(calls(), 1);
		assert.match(note() ?? "", /agreeable run: "yes, do that"/);
		await turn();
		assert.equal(calls(), 1);
	});

	test("stays silent while the session is AFK", async () => {
		const { turn, calls, note } = await load({ afk: true });
		for (let i = 0; i < 4; i++) await turn();
		assert.equal(calls(), 0);
		assert.equal(note(), undefined);
	});
});

describe("recentReplies", () => {
	const message = (role: string, text: string) => ({ type: "message", message: { role, content: [{ type: "text", text }] } });

	test("pairs each of the last user messages with the lead text before it", () => {
		const entries = [message("user", "start"), message("assistant", "Option A or B?"), message("user", "A"), message("assistant", "Done. Next I add tests."), message("user", "ok")];
		assert.equal(recentReplies(entries, 2), "- lead: Option A or B?\n  user: A\n- lead: Done. Next I add tests.\n  user: ok");
	});

	test("is empty with no user message", () => {
		assert.equal(recentReplies([message("assistant", "hi")]), "");
	});
});
