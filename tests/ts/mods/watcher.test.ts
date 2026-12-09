import assert from "node:assert/strict";
import { test } from "node:test";
import { loadMod } from "../mod-helpers.ts";

const REPLY = '```json\n{"memory_candidates": [{"quote": "I always want tabs", "confidence": 0.9}]}\n```';

/** A fake mods API with a memory watcher on `haiku`, a session of one user turn, and a model that flags that turn. */
function fakeSession() {
	const calls: { model: string; prompt: string }[] = [];
	const noop = async () => {};
	const messages = [{ role: "user", text: "I always want tabs", toolUses: [] as object[] }, { role: "assistant", text: "ok", toolUses: [{ tool: "Read", input: { path: "a" }, text: "body" }] }];
	const $ = {
		tool: { register: noop },
		command: { register: noop },
		fs: { read: async () => JSON.stringify({ memoryWatcher: true, memoryWatcherModel: "haiku" }) },
		session: { usage: async () => ({ context: { percent: 10 } }), messages: async () => messages },
		model: {
			complete: async (request: { model: string; prompt: string }) => {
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
	assert.match(calls[1].prompt, /^user: after compaction$/);
});
