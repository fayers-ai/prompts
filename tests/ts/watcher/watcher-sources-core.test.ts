import assert from "node:assert/strict";
import { test } from "node:test";
import { memoryUrl, shortlist } from "../../../src/llm_prompts/prompts/pi/extensions/core/readers/index.js";

test("memoryUrl prefers the env URL, then the memory server of mcp.json, then the default port", () => {
	const config = JSON.stringify({ mcpServers: { memory: { url: "http://localhost:9000/mcp" } } });
	assert.equal(memoryUrl("http://localhost:1/mcp", config), "http://localhost:1/mcp");
	assert.equal(memoryUrl(undefined, config), "http://localhost:9000/mcp");
	assert.equal(memoryUrl(undefined, "not json"), "http://localhost:8000/mcp");
	assert.equal(memoryUrl(undefined, undefined), "http://localhost:8000/mcp");
});

test("shortlist leaves out an item that shares only a common word with the delta", () => {
	assert.equal(shortlist([{ id: "a", title: "the cache" }, { id: "b", title: "fix and the tests" }], "the user ran the build"), "");
	assert.equal(shortlist([{ id: "a", title: "the cache" }], "the cache broke"), "- a: the cache");
});
