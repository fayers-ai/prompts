import assert from "node:assert/strict";
import { test } from "vitest";
import { loadMod } from "../mod-helpers.ts";

const REPLY = '```json\n{"memory_candidates": [{"quote": "I always want tabs", "confidence": 0.9}]}\n```';

/** A fake mods API with a memory watcher on `haiku`, a session of one user turn, and a model that flags that turn. */
function fakeSession(config: object = { memoryWatcher: true, memoryWatcherModel: "haiku" }, gh = async (_argv: string[]) => ({ exitCode: 0, stdout: "[]" })) {
	const calls: { model: string; prompt: string; system: string }[] = [];
	const noop = async () => {};
	const messages = [{ role: "user", text: "I always want tabs", toolUses: [] as object[] }, { role: "assistant", text: "ok", toolUses: [{ tool: "Read", input: { path: "a" }, text: "body" }] }];
	const $ = {
		tool: { register: noop },
		command: { register: noop },
		session: { id: async () => "session", root: async () => "/repo", usage: async () => ({ context: { percent: 10 } }), messages: async () => messages },
		fs: { read: async () => JSON.stringify(config), write: noop },
		env: { get: async () => undefined },
		process: { run: async (argv: string[]) => ["mkdir", "mktemp", "mv", "rm"].includes(argv[0]) || argv[2] === "echo $PPID" ? { exitCode: 0, stdout: argv[0] === "mktemp" ? "/tmp/mock-claim" : "123" } : gh(argv) },
		model: {
			complete: async (request: { model: string; prompt: string; system: string }) => {
				calls.push(request);
				return { isAnswered: true, text: REPLY };
			},
		},
		ui: { invalidate: () => {}, toast: () => {} },
		clock: { now: async () => 0, after: () => ({ cancel: () => {} }) },
	};
	return { $, calls, messages };
}

const settle = () => new Promise((resolve) => setImmediate(resolve));

test("a main turn goes to the watcher model, and its findings reach the next prompt, the status line and /watcher", async () => {
	const mod = await loadMod("index.js");
	const { $, calls } = fakeSession();
	await Promise.all(mod.fire("session.start", $, {}));
	await Promise.all(mod.fire("turn.complete", $, { agentId: "main" }));
	await settle();
	assert.equal(calls.length, 1);
	assert.equal(calls[0].model, "haiku");
	assert.match(calls[0].prompt, /user: I always want tabs\nassistant: ok\ncall Read \{"path":"a"\}\nresult Read: body/);
	const [submitted] = await Promise.all(mod.fire("prompt.submit", $, { text: "next" }));
	assert.match(submitted.context.join("\n"), /- memory candidate: "I always want tabs"/);
	const [again] = await Promise.all(mod.fire("prompt.submit", $, { text: "again" }));
	assert.equal(again.context, undefined);
	const rendered = await Promise.all(mod.fire("ui.render", $, { component: "StatusLine", props: { text: "ctx" } }));
	assert.ok(rendered.some((each) => each.props.text === "ctx\nMemory watcher: 1 flagged"));
	const [shown] = await Promise.all(mod.fire("command.run", $, { command: "watcher" }));
	assert.match(shown.text, /Memory watcher: haiku, 1 calls\n- memory candidate: "I always want tabs"/);
});

test("a delegate's turn and a turn with no new user message go to no watcher, and a compacted session is watched again", async () => {
	const mod = await loadMod("index.js");
	const { $, calls, messages } = fakeSession();
	await Promise.all(mod.fire("session.start", $, {}));
	await Promise.all(mod.fire("turn.complete", $, { agentId: "agent-1" }));
	await Promise.all(mod.fire("turn.complete", $, { agentId: "main" }));
	await settle();
	await Promise.all(mod.fire("turn.complete", $, { agentId: "main" }));
	await settle();
	assert.equal(calls.length, 1);
	messages.splice(0, messages.length, { role: "user", text: "after compaction", toolUses: [] });
	await Promise.all(mod.fire("turn.complete", $, { agentId: "main" }));
	await settle();
	assert.equal(calls.length, 2);
	assert.match(calls[1].prompt, /^<turn>\nuser: after compaction\n<\/turn>\nNow reply with only the JSON object/);
});

test("a watcher naming the github-issues source gets the open issues of the configured repos in its prompt", async () => {
	const mod = await loadMod("index.js");
	const config = { ownRepos: ["github.com/acme/app"], watchers: [{ name: "w", model: "haiku", flags: { a: "b" }, context: ["github-issues"] }] };
	const gh = async (argv: string[]) => ({ exitCode: 0, stdout: argv.includes("acme/app") ? JSON.stringify([{ number: 7, title: "tabs ignored" }]) : "[]" });
	const { $, calls } = fakeSession(config, gh);
	await Promise.all(mod.fire("session.start", $, {}));
	await Promise.all(mod.fire("turn.complete", $, { agentId: "main" }));
	await settle();
	assert.match(calls[0].system, /Known work:\n- acme\/app#7: tabs ignored/);
});

test("the github-issues source leaves no timer running once gh answers", async () => {
	const mod = await loadMod("index.js");
	const config = { ownRepos: ["github.com/acme/app"], watchers: [{ name: "w", model: "haiku", flags: { a: "b" }, context: ["github-issues"] }] };
	const { $ } = fakeSession(config);
	const live = new Set<unknown>();
	const { setTimeout: realSet, clearTimeout: realClear } = globalThis;
	globalThis.setTimeout = ((fn: () => void, ms?: number) => {
		const timer = realSet(fn, ms);
		if (ms === 20_000) live.add(timer);
		return timer;
	}) as typeof setTimeout;
	globalThis.clearTimeout = ((timer: any) => (live.delete(timer), realClear(timer))) as typeof clearTimeout;
	try {
		await Promise.all(mod.fire("session.start", $, {}));
		await Promise.all(mod.fire("turn.complete", $, { agentId: "main" }));
		await settle();
	} finally {
		globalThis.setTimeout = realSet;
		globalThis.clearTimeout = realClear;
		for (const timer of live) realClear(timer as any);
	}
	assert.equal(live.size, 0);
});

test("the memory-tasks source calls the memory server that ~/.claude.json names", async () => {
	const mod = await loadMod("index.js");
	const config = { watchers: [{ name: "w", model: "haiku", flags: { a: "b" }, context: ["memory-tasks"] }] };
	const session = fakeSession(config);
	const { calls } = session;
	const $: any = session.$;
	const read = $.fs.read;
	$.fs.read = async (file: string) => {
		if (file === "/home/me/.claude.json") return JSON.stringify({ mcpServers: { memory: { url: "http://localhost:9123/mcp" } } });
		return read();
	};
	$.env.get = async (name: string) => (name === "HOME" ? "/home/me" : undefined);
	const urls: string[] = [];
	const realFetch = globalThis.fetch;
	globalThis.fetch = (async (url: string) => (urls.push(url), { ok: true, json: async () => ({}) })) as any;
	try {
		await Promise.all(mod.fire("session.start", $, {}));
		await Promise.all(mod.fire("turn.complete", $, { agentId: "main" }));
		await settle();
	} finally {
		globalThis.fetch = realFetch;
	}
	assert.ok(calls.length && urls.length);
	assert.ok(urls.every((url) => url.startsWith("http://localhost:9123/api/call/")));
});

test("a dry work watcher logs its finding as would: in /watcher, adds no note and skips a turn with a work add", async () => {
	const mod = await loadMod("index.js");
	const { $, calls, messages } = fakeSession({ workWatcher: true, workWatcherModel: "haiku", workWatcherDryRun: true });
	$.model.complete = async (request: any) => (calls.push(request), { isAnswered: true, text: '{"new_ask": {"quote": "I always want tabs", "confidence": 0.9}}' });
	const realFetch = globalThis.fetch;
	globalThis.fetch = (async () => ({ ok: true, json: async () => ({}) })) as any;
	await Promise.all(mod.fire("session.start", $, {}));
	await Promise.all(mod.fire("turn.complete", $, { agentId: "main" }));
	await settle();
	const [submitted] = await Promise.all(mod.fire("prompt.submit", $, { text: "next" }));
	assert.equal(submitted.context, undefined);
	const [shown] = await Promise.all(mod.fire("command.run", $, { command: "watcher" }));
	assert.match(shown.text, /Work watcher: haiku \(dry run\), 1 calls\n- would: work add: "I always want tabs"/);
	messages.splice(0, messages.length, { role: "user", text: "again", toolUses: [{ tool: "work", input: { action: "add", text: "x" }, text: "ok" }] });
	await Promise.all(mod.fire("turn.complete", $, { agentId: "main" }));
	await settle();
	globalThis.fetch = realFetch;
	assert.equal(calls.length, 1);
});

test("a user-message watcher gets no turn", async () => {
	const mod = await loadMod("index.js");
	const { $, calls } = fakeSession({ watchers: [{ name: "tone", flags: { rude: "the user is rude." }, model: "haiku", trigger: "user_message" }] });
	await Promise.all(mod.fire("session.start", $, {}));
	await Promise.all(mod.fire("turn.complete", $, { agentId: "main" }));
	await settle();
	assert.equal(calls.length, 0);
});
