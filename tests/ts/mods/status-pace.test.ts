import assert from "node:assert/strict";
import { test } from "node:test";
import { loadMod } from "../mod-helpers.ts";

const MINUTE = 60_000;

test("the status line shows the billed token total, its pace per minute and the session cost", async () => {
	const mod = await loadMod("index.js");
	let now = 0;
	const $ = { ui: { invalidate: () => {} }, clock: { now: async () => now }, session: { usage: async () => ({ context: { percent: 40 }, cost: { usd: 1.5 } }) } };
	const render = async () => (await Promise.all(mod.fire("ui.render", $, { component: "StatusLine", props: { text: "" } })))[0].props.text;
	assert.equal(await render(), "ctx 40% | cache: none | \u03a30 0/min $1.50");
	const usage = { input_tokens: 1000, output_tokens: 500, cache_read_input_tokens: 2000, cache_creation_input_tokens: 500, ephemeral_5m_input_tokens: 500 };
	await Promise.all(mod.fire("turn.complete", $, { answer: "", agentId: "main", usage }));
	now = 2 * MINUTE;
	assert.equal(await render(), "ctx 40% | cache: none | \u03a34k 2k/min $1.50");
});
