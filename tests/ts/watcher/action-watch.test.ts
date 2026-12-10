import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { test } from "node:test";
import { loadExtension, tempDir } from "../helpers.ts";

const WATCHER = { name: "guard", label: "Guard watcher", flags: { risky: "a command that deletes data." }, model: "cheap/small", before: ["bash"] };

async function load(reply: object, { hasUI = true, allow = false } = {}) {
	const agentDir = tempDir("action-watch");
	fs.mkdirSync(path.join(agentDir, "pi-context"), { recursive: true });
	fs.writeFileSync(path.join(agentDir, "pi-context", "forks.json"), JSON.stringify({ watchers: [WATCHER] }));
	const sent: string[] = [];
	const answer = { stopReason: "stop", content: [{ type: "text", text: JSON.stringify(reply) }], usage: { input: 10, output: 5, cost: { total: 0.01 } } };
	const modelRegistry = { find: (provider: string, id: string) => ({ provider, id }), streamSimple: (_m: unknown, request: any) => (sent.push(request.messages[0].content), { result: async () => answer }) };
	const asked: string[] = [];
	const ext = await loadExtension("action-watch/index", { agentDir, pi: { appendUsage: () => {} }, ctx: { modelRegistry, hasUI } as any });
	(ext.ctx as any).ui.confirm = async (title: string, message: string) => (asked.push(`${title}\n${message}`), allow);
	const call = (toolName: string, input: object) => ext.fire("tool_call", { toolName, toolCallId: "c1", input });
	return { call, sent, asked };
}

const RISKY = { risky: { quote: "rm -r data", confidence: 0.9 } };

test("an action watcher blocks a flagged call of its tools until the user allows it once", async () => {
	const denied = await load(RISKY);
	assert.equal(await denied.call("read", { path: "a" }), undefined);
	assert.equal(denied.sent.length, 0);
	const blocked = await denied.call("bash", { command: "rm -r data" });
	assert.match(denied.sent[0], /bash[\s\S]*rm -r data/);
	assert.match(denied.asked[0], /Guard watcher[\s\S]*rm -r data/);
	assert.equal(blocked.block, true);
	assert.match(blocked.reason, /Guard watcher: risky: "rm -r data"[\s\S]*only the user can allow/);
	const allowed = await load(RISKY, { allow: true });
	assert.equal(await allowed.call("bash", { command: "rm -r data" }), undefined);
	assert.equal(await (await load({ risky: null })).call("bash", { command: "ls" }), undefined);
});

test("in a headless session a flagged call stays blocked, and a failed check blocks too", async () => {
	const headless = await load(RISKY, { hasUI: false });
	assert.equal((await headless.call("bash", { command: "rm -r data" })).block, true);
	assert.equal(headless.asked.length, 0);
	process.env.PI_CONTEXT_HEADLESS = "1";
	try {
		const marked = await load(RISKY, { allow: true });
		assert.equal((await marked.call("bash", { command: "rm -r data" })).block, true);
		assert.equal(marked.asked.length, 0);
	} finally {
		delete process.env.PI_CONTEXT_HEADLESS;
	}
	const failed = await (await load("not json" as unknown as object, { hasUI: false })).call("bash", { command: "ls" });
	assert.equal(failed.block, true);
	assert.match(failed.reason, /could not check/);
	const long = await load({ risky: null }, { hasUI: false });
	const tooLong = await long.call("bash", { command: `ls ${"x".repeat(20_000)}` });
	assert.match(tooLong.reason, /could not check this call: its input is over 20000 characters/);
	assert.equal(long.sent.length, 0);
});

test("a reply without the asked JSON shape blocks as a failed check", async () => {
	for (const reply of [{}, [], { risky: "yes" }, { risky: { confidence: 0.9 } }, { risky: [1] }]) {
		const result = await (await load(reply, { hasUI: false })).call("bash", { command: "ls" });
		assert.match(result?.reason ?? "", /could not check/, JSON.stringify(reply));
	}
	assert.equal(await (await load({ risky: { quote: "ls", confidence: 0.1 } })).call("bash", { command: "ls" }), undefined);
});
