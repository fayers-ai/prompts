import assert from "node:assert/strict";
import { describe, test } from "node:test";
import { deltaLine } from "../../../src/llm_prompts/prompts/pi/extensions/core/watcher/index.js";

describe("deltaLine", () => {
	test("a text block whose text is an object shows no [object Object]", () => {
		const content = [{ type: "text", text: { a: 1 } }, { type: "text", text: "kept" }, { type: "text", text: ["x"] }];
		assert.equal(deltaLine({ role: "toolResult", toolName: "mcp", content } as any), "result mcp: kept");
	});

	test("a message whose only text is an object gives no line", () => {
		assert.equal(deltaLine({ role: "toolResult", toolName: "mcp", content: [{ type: "text", text: { a: 1 } }] } as any), undefined);
	});
});
