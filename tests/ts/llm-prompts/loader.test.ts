import assert from "node:assert/strict";
import { test } from "vitest";
import { loadExtension } from "../helpers.ts";

test("the llm-prompts extension runs each of its features", async () => {
	const ext = await loadExtension("llm-prompts/index");
	const shown = ext.pi.markdownTransformer("Done.\nSources: read a.ts", { messageType: "assistant", isStreaming: false });
	assert.equal(shown, "Done.\n\x1b[2mSources: read a.ts\x1b[22m");
	await ext.fire("input", { text: "/skill:no-yap", source: "interactive" });
	assert.deepEqual(ext.pi.appended, [["no-yap", { on: true }]]);
});
