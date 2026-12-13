import assert from "node:assert/strict";
import { join } from "node:path";
import { test } from "node:test";
import { pathToFileURL } from "node:url";
import { loadMod } from "../mod-helpers.ts";

/** One model request of `cached` read and `written` re-written tokens, run through the mod's `turn.step` hook. */
async function step(fire: any, $: object, cached: number, written: number, agentId?: string) {
	const usage = { input_tokens: 10, output_tokens: 10, cache_read_input_tokens: cached, cache_creation_input_tokens: written };
	const next = async function* () {
		yield { type: "text" };
		return { usage };
	};
	const [hook] = fire("turn.step", $, { agentId }, next);
	const stream = hook as AsyncGenerator<unknown, { usage: object }>;
	let done = await stream.next();
	while (!done.done) done = await stream.next();
	return done.value;
}

function session() {
	const clock = { now: 0 };
	const $ = { fs: { read: async () => JSON.stringify({ cacheMissTokens: 20_000 }) }, clock: { now: async () => clock.now }, session: { usage: async () => ({ promptCache: { ttl: "5m" } }) } };
	return { $, clock };
}

/** The mod's cache-miss hooks, and the context its note adds to the next prompt. */
async function load() {
	const { plugin, fire } = await loadMod("index.js");
	const { addCacheNote } = await import(pathToFileURL(join(plugin, "hooks/notes/cache-miss.js")).href);
	return { fire, submitted: () => addCacheNote({ text: "next" }).context };
}

test("a request that re-writes a cached prefix after an idle gap adds a note naming the cause", async () => {
	const { fire, submitted } = await load();
	const { $, clock } = session();
	await step(fire, $, 0, 50_000);
	clock.now = 10 * 60_000;
	const result = await step(fire, $, 0, 51_000);
	assert.deepEqual(result.usage, { input_tokens: 10, output_tokens: 10, cache_read_input_tokens: 0, cache_creation_input_tokens: 51_000 });
	const context = submitted();
	assert.equal(context.length, 1);
	assert.match(context[0], /^\[cache\] miss: 50k re-written after a 10 min idle gap\. If an extension or your own action caused it, fix that\.$/);
	assert.equal(submitted(), undefined);
});

test("a miss with no idle gap names no cause, and a warm request or a subagent's first request adds no note", async () => {
	const { fire, submitted } = await load();
	const { $, clock } = session();
	await step(fire, $, 0, 50_000);
	await step(fire, $, 0, 30_000, "a1");
	clock.now = 60_000;
	await step(fire, $, 50_000, 1_000);
	assert.equal(submitted(), undefined);
	await step(fire, $, 1_000, 50_000);
	assert.match((submitted())[0], /50k re-written after cause unknown\./);
});
