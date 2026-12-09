import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { after, describe, test } from "node:test";
import { loadExtension, useEnv } from "../helpers.ts";
import { writeLeadPrefix } from "../../../src/llm_prompts/prompts/pi/extensions/pi-context/bridge.ts";

const state = fs.mkdtempSync(path.join(os.tmpdir(), "pi-context-prefix-cache-"));
after(() => fs.rmSync(state, { recursive: true }));

describe("main session prompt cache", () => {
	useEnv(() => ({ PI_CONTEXT_STATE_DIR: fs.mkdtempSync(path.join(state, "run-")) }));
	const warmups: unknown[] = [];
	const modelRegistry = { streamSimple: (model: unknown, _context: unknown, options: { onPayload: (payload: unknown, model: unknown) => unknown }) => ({ result: async () => (warmups.push(await options.onPayload({}, model)), { usage: { input: 0, output: 1 } }) }) };
	/** Fires the first provider request of a new main session. */
	const request = async (session: string, system: string, text: string) => {
		const ext = await loadExtension("pi-context/index", { pi: { appendUsage: () => {} } });
		const payload = { model: "gpt", input: [{ role: "developer", content: system }, { role: "user", content: text }], tools: [{ type: "function", name: "read" }], prompt_cache_key: session, stream: true };
		return ext.fire("before_provider_request", { payload }, ext.makeCtx({ model: { provider: "openai", id: "gpt" }, modelRegistry } as never));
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
});
