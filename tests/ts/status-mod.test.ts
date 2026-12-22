import assert from "node:assert/strict";
import { test } from "vitest";
import { loadMod } from "./mod-helpers.ts";

const PORCELAIN = "## main...origin/main [ahead 2]\n M a.ts\n?? b.ts\n";
const ROOT = "/work/repo";

function fakeSession(surface: object | null = { id: "tui" }) {
	const registered: string[] = [];
	const run = async (_argv: string[], options?: { cwd?: string }) => (options?.cwd === ROOT ? { exitCode: 0, stdout: PORCELAIN, stderr: "" } : { exitCode: 128, stdout: "", stderr: "not a git repository" });
	const appended: unknown[] = [];
	const $ = { clock: { now: async () => 0 }, session: { root: async () => ROOT, surface: async () => surface, append: async (m: unknown) => appended.push(m) }, tool: { register: async () => {} }, command: { register: async ({ name }: { name: string }) => registered.push(name) }, ui: { invalidate: () => {}, toast: () => {} }, process: { run }, env: { get: async () => undefined }, fs: { read: async () => { throw new Error("no file"); } } };
	return { $, registered, appended };
}

test("the asks command lists the pinned asks", async () => {
	const mod = await loadMod("index.js");
	const { $, registered } = fakeSession();
	await Promise.all(mod.fire("session.start", $, {}));
	assert.deepEqual(registered, ["asks", "answer", "state", "back", "watcher"]);
	const run = async () => (await Promise.all(mod.fire("command.run", $, { command: "asks", args: "" })))[0].text;
	assert.equal(await run(), "no pending asks");
	await Promise.all(mod.fire("tool.call", $, { action: "add", text: "ok to push?" }));
	assert.equal(await run(), "a1: ok to push?");
});

test("the answer command resolves the ask and sends the answer as a user message", async () => {
	const mod = await loadMod("index.js");
	const { $, appended } = fakeSession();
	const run = async (args: string) => (await Promise.all(mod.fire("command.run", $, { command: "answer", args })))[0].text;
	await Promise.all(mod.fire("tool.call", $, { action: "add", text: "ok to push?" }));
	assert.match(await run("zz hi"), /unknown ask "zz"/);
	assert.deepEqual(appended, []);
	assert.equal(await run("a1 yes"), "answered a1");
	assert.deepEqual(appended, [{ message: { type: "user", name: "fai.answer", content: [{ type: "text", text: "Answer to a1: yes" }] } }]);
	assert.equal((await Promise.all(mod.fire("command.run", $, { command: "asks", args: "" })))[0].text, "no pending asks");
});

/** What the mod answers to a typed prompt: its text, or the prompt it passes on to the model. */
async function submit(text: string, surface?: object | null) {
	const mod = await loadMod("index.js");
	const { $ } = fakeSession(surface);
	await Promise.all(mod.fire("tool.call", $, { action: "add", text: "ok to push?" }));
	return (await Promise.all(mod.fire("prompt.submit", $, { text }, async (e) => ({ passed: e.text }))))[0];
}

test("the bare words status and asks answer by dropping the prompt with the view on one line as its reason, in a session something draws", async () => {
	assert.deepEqual(await submit("status"), { drop: "git: main [ahead 2], 2 dirty | work 0/3 | doing: none | queued: none | waiting on you: | ask a1: ok to push?" });
	assert.deepEqual(await submit(" Asks? "), { drop: "a1: ok to push?" });
	assert.deepEqual(await submit("status of the build"), { passed: "status of the build" });
	assert.deepEqual(await submit("status", null), { passed: "status" });
});

test("the state command shows git and the pinned asks without a model turn", async () => {
	const mod = await loadMod("index.js");
	const { $ } = fakeSession();
	const run = async () => (await Promise.all(mod.fire("command.run", $, { command: "state", args: "" })))[0].text;
	assert.equal(await run(), "git: main [ahead 2], 2 dirty\nwork 0/3\ndoing: none\nqueued: none\nwaiting on you: none");
	await Promise.all(mod.fire("tool.call", $, { action: "add", text: "ok to push?" }));
	assert.equal(await run(), "git: main [ahead 2], 2 dirty\nwork 0/3\ndoing: none\nqueued: none\nwaiting on you:\n  ask a1: ok to push?");
});
