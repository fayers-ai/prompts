import assert from "node:assert/strict";
import { test } from "node:test";
import { coldKey, warmUp } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/forks/cache/warmup.ts";

test("a cold worker with the same prompt prefix as one still on its first request waits for it, and one with another model does not", async () => {
	const route = { socket: "a" };
	const waits: string[] = [];
	const leader = await warmUp(coldKey("stub/m", "reader", ["s"], route));
	const follower = warmUp(coldKey("stub/m", "reader", ["s"], route), (waiting) => waits.push(`same:${waiting}`));
	const other = await warmUp(coldKey("stub/other", "reader", ["s"], route), (waiting) => waits.push(`other:${waiting}`));
	assert.deepEqual(waits, ["same:true"]);
	leader();
	(await follower)();
	other();
	assert.deepEqual(waits, ["same:true", "same:false"]);
});
