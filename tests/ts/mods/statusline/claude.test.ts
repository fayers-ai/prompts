import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { test } from "node:test";

const script = new URL("../../../../src/llm_prompts/prompts/claude-code/statusline.js", import.meta.url).pathname;
const run = (input: unknown) => spawnSync("node", [script], { input: JSON.stringify(input), encoding: "utf8" }).stdout.trim();

test("the Claude status line shows context, cache and cost from its stdin JSON", () => {
	const out = run({ context_window: { used_percentage: 41.6, current_usage: { input_tokens: 100, cache_creation_input_tokens: 100, cache_read_input_tokens: 800 } }, cost: { total_cost_usd: 1.5 } });
	assert.equal(out, "ctx 42% | cache 80% | $1.50");
});

test("the Claude status line leaves out what the JSON lacks", () => {
	assert.equal(run({}), "");
	assert.equal(run({ cost: { total_cost_usd: 0.25 } }), "$0.25");
});
