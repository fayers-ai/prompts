import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { afterAll, describe, test } from "vitest";
import { loadExtension, useEnv } from "../helpers.ts";
import { writeLeadPrefix } from "../../../src/llm_prompts/prompts/pi/extensions/pi-context/bridge.ts";

const state = fs.mkdtempSync(path.join(os.tmpdir(), "pi-context-prefix-cache-"));
afterAll(() => fs.rmSync(state, { recursive: true }));

describe("main session prompt cache", () => {
	useEnv(() => ({ PI_CONTEXT_STATE_DIR: fs.mkdtempSync(path.join(state, "run-")) }));
	const warmups: unknown[] = [];
	/** How the provider route answers a warm-up: whether pi sends its output limit, and how the request ends. */
	const route = { limit: true, stopReason: "stop" };
	const modelRegistry = {
		streamSimple: (model: { id: string }, _context: unknown, options: { maxTokens?: number; onPayload: (payload: unknown, model: unknown) => unknown }) => ({
			result: async () => {
				try {
					warmups.push(await options.onPayload({ model: model.id, ...(route.limit && { max_output_tokens: options.maxTokens }) }, model));
				} catch {
					return { stopReason: "error", usage: { input: 0, output: 0 } };
				}
				return { stopReason: route.stopReason, usage: { input: 0, output: 1 } };
			},
		}),
	};
	const tick = () => new Promise((resolve) => setImmediate(resolve));
	/** Fires the first provider request of a new main session. */
	const request = async (session: string, system: string, text: string, model: object = { provider: "openai", id: "gpt" }) => {
		const ext = await loadExtension("pi-context/index", { pi: { appendUsage: () => {} } });
		const payload = { model: "gpt", input: [{ role: "developer", content: system }, { role: "user", content: text }], tools: [{ type: "function", name: "read" }], prompt_cache_key: session, stream: true };
		const sent = await ext.fire("before_provider_request", { payload }, ext.makeCtx({ model, modelRegistry } as never));
		for (let i = 0; i < 20; i++) await tick();
		return sent;
	};

	test("sessions with the same model, system prompt and tools send one prompt cache key, which warm forks inherit", async () => {
		const first = await request("session-a", "system", "hi");
		const dir = process.env.PI_CONTEXT_STATE_DIR!;
		writeLeadPrefix(dir);
		const second = await request("session-b", "system", "a longer first message");
		const other = await request("session-c", "another system", "hi");
		assert.equal(second.prompt_cache_key, first.prompt_cache_key);
		assert.notEqual(other.prompt_cache_key, first.prompt_cache_key);
		assert.ok(first.prompt_cache_key !== "session-a" && first.prompt_cache_key.length <= 64);
		assert.equal(JSON.parse(fs.readFileSync(path.join(dir, "lead-prefix.json"), "utf8")).prompt_cache_key, first.prompt_cache_key);
	});

	test("the first session of a prefix sends one warm-up request that ends at the system prompt and tools", async () => {
		warmups.length = 0;
		const first = await request("session-a", "system", "hi");
		await request("session-b", "system", "a longer first message");
		const other = await request("session-c", "another system", "hi");
		for (let i = 0; i < 50 && warmups.length < 2; i++) await tick();
		assert.deepEqual(
			warmups,
			[first, other].map((sent) => ({ ...sent, input: sent.input.slice(0, 1), max_output_tokens: 16 })),
		);
	});

	test("no warm-up runs on a virtual model or a route that drops the output limit, and only a warm-up that succeeds marks its prefix warm", async () => {
		warmups.length = 0;
		await request("session-a", "virtual", "hi", { provider: "router", id: "auto", api: "pi-virtual" });
		route.limit = false;
		await request("session-b", "no limit", "hi");
		assert.equal(warmups.length, 0);
		route.limit = true;
		route.stopReason = "error";
		await request("session-c", "no limit", "hi");
		route.stopReason = "stop";
		await request("session-d", "no limit", "hi");
		await request("session-e", "no limit", "hi");
		assert.equal(warmups.length, 2);
	});
});
