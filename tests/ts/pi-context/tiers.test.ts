import assert from "node:assert/strict";
import { test } from "node:test";
import { newestOfTier } from "../../../src/llm_prompts/prompts/pi/extensions/pi-context/forks/tiers.ts";

const available = [
	{ provider: "a", id: "claude-sonnet-4-6" },
	{ provider: "a", id: "claude-sonnet-5-5-20260101" },
	{ provider: "b", id: "claude-sonnet-5-5" },
	{ provider: "a", id: "claude-opus-4-1" },
];

test("a tier resolves to the newest available model of its family, the first listed on a tie", () => {
	assert.equal(newestOfTier("sonnet", available), "a/claude-sonnet-5-5-20260101");
	assert.equal(newestOfTier("opus", available), "a/claude-opus-4-1");
});

test("a tier with no available model resolves to nothing", () => {
	assert.equal(newestOfTier("haiku", available), undefined);
});
