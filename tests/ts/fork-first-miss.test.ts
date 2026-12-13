import assert from "node:assert/strict";
import { describe, test } from "node:test";
import { firstMissNote } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/forks/report.ts";

const usage = (cacheRead: number, cacheWrite: number) => ({ input: 10, output: 5, cacheRead, cacheWrite });

describe("fork first-request cache miss", () => {
	test("names the tokens written when a fork that waited for the prefix still wrote it", () => {
		assert.match(firstMissNote(usage(0, 36798), true, 20000) ?? "", /\[cache\] miss: 37k tokens written .*another fork with the same prefix/);
	});

	test("stays silent for a fork that was first with its prefix", () => {
		assert.equal(firstMissNote(usage(0, 36798), false, 20000), undefined);
	});

	test("stays silent when the fork read the prefix or wrote less than the threshold", () => {
		assert.equal(firstMissNote(usage(36000, 800), true, 20000), undefined);
		assert.equal(firstMissNote(usage(0, 5000), true, 20000), undefined);
		assert.equal(firstMissNote(undefined, true, 20000), undefined);
	});
});
