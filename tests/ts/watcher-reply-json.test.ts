import assert from "node:assert/strict";
import { describe, test } from "node:test";
// @ts-ignore js module
import { replyObject } from "../../src/llm_prompts/prompts/pi/extensions/core/watcher/findings.js";

describe("replyObject", () => {
	test("reads a plain object", () => assert.deepEqual(replyObject('{"a":1}'), { a: 1 }));
	test("reads a fenced object with trailing prose holding braces", () => {
		assert.deepEqual(replyObject('```json\n{"a":{"b":1}}\n```\nNote: use {x} here.'), { a: { b: 1 } });
	});
	test("skips leading prose braces", () => assert.deepEqual(replyObject('see {not json} then {"a":2}'), { a: 2 }));
	test("handles braces inside strings", () => assert.deepEqual(replyObject('{"q":"a } b"} done }'), { q: "a } b" }));
	test("returns undefined without an object", () => assert.equal(replyObject("no json {"), undefined));
});
