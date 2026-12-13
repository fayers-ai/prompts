import assert from "node:assert/strict";
import { test } from "node:test";
import { watcherFindings, watcherRegistry } from "../../../src/llm_prompts/prompts/pi/extensions/core/watcher/index.js";

const turn = ["user: fix the cache crash", "assistant: I will also rewrite the parser", "call bash {\"command\":\"ls\"}", "result bash: parser.js"].join("\n");
const work = watcherRegistry(() => undefined).find(({ name }) => name === "work")!;
const reply = (quote: string) => JSON.stringify({ new_ask: { quote, confidence: 0.9 } });

test("the work watcher keeps a quote from a user message", () => {
	assert.equal(watcherFindings(reply("fix the cache crash"), [work], turn)?.work.length, 1);
});

test("the work watcher drops a quote from assistant or tool text", () => {
	assert.equal(watcherFindings(reply("rewrite the parser"), [work], turn)?.work.length, 0);
	assert.equal(watcherFindings(reply("parser.js"), [work], turn)?.work.length, 0);
});

test("the work watcher keeps one finding per user quote", () => {
	const both = JSON.stringify({ overlap_ask: { quote: "fix the cache crash", confidence: 0.9 }, overlap_fork: { quote: "fix  the cache crash", confidence: 0.9 } });
	const found = watcherFindings(both, [work], turn)?.work;
	assert.equal(found?.length, 1);
	assert.equal(found?.[0].kind, "overlap_ask");
});
