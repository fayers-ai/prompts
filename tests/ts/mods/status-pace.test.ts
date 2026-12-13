import assert from "node:assert/strict";
import { test } from "node:test";
import { loadMod } from "../mod-helpers.ts";

const MINUTE = 60_000;

test("the footer leaves out context, cache and cost where the frontend declares its own status line shows them", async () => {
	const mod = await loadMod("index.js");
	let now = 0;
	const $ = { ui: { invalidate: () => {} }, clock: { now: async () => now }, session: { usage: async () => ({ context: { percent: 40 }, cost: { usd: 1.5 } }) } };
	const render = async () => (await Promise.all(mod.fire("ui.render", $, { component: "StatusLine", props: { text: "" } })))[0].props.text;
	assert.equal(await render(), "\u03a30 0/min");
	const usage = { input_tokens: 1000, output_tokens: 500, cache_read_input_tokens: 2000, cache_creation_input_tokens: 500, ephemeral_5m_input_tokens: 500 };
	await Promise.all(mod.fire("turn.complete", $, { answer: "", agentId: "main", usage }));
	now = 2 * MINUTE;
	assert.equal(await render(), "\u03a34k 2k/min");
});

test("the shared footer row keeps every item for a frontend that declares no status line of its own", async () => {
	const { footerUsageRow } = await import("../../../src/llm_prompts/prompts/pi/extensions/core/status.js");
	const usage = { context: { percent: 40 }, cost: { usd: 1.5 } };
	assert.equal(footerUsageRow(usage, 0, 0, 0), "ctx 40% | cache: none | \u03a30 0/min $1.50");
	assert.equal(footerUsageRow(usage, 0, 0, 0, ["cost"]), "ctx 40% | cache: none | \u03a30 0/min");
});
