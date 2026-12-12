import assert from "node:assert/strict";
import { test } from "node:test";
import { MAX_QUOTE_CHARS, watcherFindings } from "../../../src/llm_prompts/prompts/pi/extensions/core/watcher/findings.js";

const watchers = [{ name: "w", kinds: [["a", "Label"]] }] as any;
const quoteOf = (text: string) => watcherFindings(JSON.stringify({ a: { quote: text, confidence: 1 } }), watchers)?.w[0].quote;

test("a quote over the limit is cut at a word boundary and ends with an ellipsis", () => {
	const quote = quoteOf("word ".repeat(100))!;
	assert.ok(quote.length <= MAX_QUOTE_CHARS);
	assert.match(quote, /word\.\.\.$/);
});

test("a quote within the limit is unchanged", () => {
	assert.equal(quoteOf("short quote"), "short quote");
});
