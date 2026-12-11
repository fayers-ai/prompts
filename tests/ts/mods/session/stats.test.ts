import assert from "node:assert/strict";
import { join } from "node:path";
import { test } from "node:test";
import { pathToFileURL } from "node:url";
import { loadMod } from "../../mod-helpers.ts";

async function drain(stream: AsyncGenerator<unknown, unknown>) {
	let done = await stream.next();
	while (!done.done) done = await stream.next();
	return done.value;
}

test("the main loop's requests, tool calls, user waits and compactions are written to the session root's totals file", async () => {
	const { plugin } = await loadMod("index.js");
	const stats = await import(pathToFileURL(join(plugin, "hooks/telemetry/session-stats.js")).href);
	const clock = { now: 1_000 };
	const files = new Map<string, string>();
	const $ = {
		clock: { now: async () => clock.now },
		env: { get: async () => "/home/u" },
		session: { root: async () => "/repo/a b", usage: async () => ({ cost: { usd: 0.5 } }) },
		fs: { write: async (file: string, text: string) => void files.set(file, text) },
	};
	const request = (cached: number, written: number, agentId?: string) =>
		drain(
			stats.timeStep($, { agentId, model: "claude-opus-4" }, async function* () {
				clock.now += 2_000;
				yield { type: "text" };
				return { usage: { input_tokens: 100, output_tokens: 10, cache_read_input_tokens: cached, cache_creation_input_tokens: written } };
			}),
		);
	await request(0, 900);
	await request(5_000, 0, "a1");
	await stats.timeTool($, { tool: "Bash" }, async (e: object) => {
		clock.now += 3_000;
		return e;
	});
	await request(900, 100);
	stats.countCompaction();
	await stats.saveTurn($, {});
	clock.now += 4_000;
	await stats.countPrompt($);
	await stats.saveTurn($, { agentId: "a1" });
	await request(1_000, 0);
	await stats.saveTurn($, {});
	assert.deepEqual(JSON.parse(files.get(stats.statsFile("/home/u", "/repo/a b"))!), {
		model: "claude-opus-4",
		calls: 3,
		cost: 0.5,
		context: 3_200,
		peak: 1_100,
		cacheRead: 1_900,
		inputTokens: 300,
		outputTokens: 30,
		cacheWriteTokens: 1_000,
		toolMs: { Bash: 3_000 },
		compactions: 1,
		inferenceMs: 6_000,
		commandMs: 3_000,
		userMs: 4_000,
		wallMs: 15_000,
	});
	assert.deepEqual([...files.keys()], ["/home/u/.claude/fai-session-stats--repo-a-b.json"]);
});
