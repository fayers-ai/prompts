import assert from "node:assert/strict";
import { describe, test } from "vitest";
import { loadExtension } from "./helpers.ts";

async function transform(markdown: string, isStreaming = false) {
	const ext = await loadExtension("llm-prompts/dim-sources");
	return ext.pi.markdownTransformer(markdown, { messageType: "assistant", isStreaming }) as string;
}

describe("dim-sources", () => {
	test("the sources line is dimmed and the rest of the reply is unchanged", async () => {
		const shown = await transform('The answer is 4.\n\nSources: read "a.ts", grep "foo"\n');
		assert.equal(shown, 'The answer is 4.\n\n\x1b[2mSources: read "a.ts", grep "foo"\x1b[22m\n');
		const plain = "No lookups here.\nSource code is fine.";
		assert.equal(await transform(plain), plain);
	});
});
