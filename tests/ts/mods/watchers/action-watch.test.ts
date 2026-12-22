import assert from "node:assert/strict";
import { test } from "vitest";
import { loadMod } from "../../mod-helpers.ts";

const GUARD = { name: "guard", label: "Guard watcher", flags: { risky: "a command that deletes data." }, model: "haiku", before: ["bash"] };
const RISKY = { risky: { quote: "rm -r data", confidence: 0.9 } };

/** A fake mods API whose watchers.json holds `watcher` and whose model answers each call with `reply`. */
async function load(reply: object | undefined, watcher: object = GUARD) {
	const mod = await loadMod("index.js");
	const calls: { model: string; system: string; prompt: string }[] = [];
	const toasts: string[] = [];
	const noop = async () => {};
	const $ = {
		tool: { register: noop },
		command: { register: noop },
		fs: { read: async () => JSON.stringify({ watchers: [watcher] }), write: noop },
		env: { get: async () => undefined },
		process: { run: async (argv: string[]) => ({ exitCode: 0, stdout: argv[0] === "mktemp" ? "/tmp/mock-claim" : "123" }) },
		session: { id: async () => "session", root: async () => "/repo", usage: async () => ({ context: { percent: 10 } }), messages: async () => [{ role: "user", text: "hi", toolUses: [] }] },
		model: {
			complete: async (request: { model: string; system: string; prompt: string }) => (calls.push(request), reply ? { isAnswered: true, text: JSON.stringify(reply) } : { isAnswered: false, reason: "overloaded" }),
		},
		ui: { invalidate: () => {}, toast: (text: string) => toasts.push(text) },
		clock: { now: async () => 0, after: () => ({ cancel: () => {} }) },
	};
	await Promise.all(mod.fire("session.start", $, {}));
	const call = async (tool: string, args: object) => (await Promise.all(mod.fire("tool.call", $, { tool, tool_use_id: "t1", agentId: "main", ...args }, async () => "ran")))[0];
	return { mod, $, call, calls, toasts };
}

test("an action watcher denies a flagged call of its tools, matching the tool name in any case", async () => {
	const { call, calls } = await load(RISKY);
	assert.equal(await call("Read", { file_path: "a" }), "ran");
	assert.equal(calls.length, 0);
	const denied = await call("Bash", { command: "rm -r data" });
	assert.equal(calls[0].model, "haiku");
	assert.equal(calls[0].prompt, 'Tool: Bash\nInput: {"command":"rm -r data"}');
	assert.match(denied.deny, /Guard watcher: risky: "rm -r data"\nBlocked: only the user can allow this call/);
	assert.equal(await (await load({ risky: null })).call("Bash", { command: "ls" }), "ran");
});

test("a failed check denies the call, a dry watcher only shows a toast, and no action watcher watches turns", async () => {
	assert.match((await (await load(undefined)).call("Bash", { command: "ls" })).deny, /Guard watcher could not check this call: overloaded/);
	const dry = await load(RISKY, { ...GUARD, dryRun: true });
	assert.equal(await dry.call("Bash", { command: "rm -r data" }), "ran");
	assert.match(dry.toasts[0], /^would block: Guard watcher: risky/);
	await Promise.all(dry.mod.fire("turn.complete", dry.$, { agentId: "main" }));
	await new Promise((resolve) => setImmediate(resolve));
	assert.equal(dry.calls.length, 1);
});
