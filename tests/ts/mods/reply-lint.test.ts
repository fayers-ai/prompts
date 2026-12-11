import assert from "node:assert/strict";
import { writeFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import { pathToFileURL } from "node:url";
import { loadMod } from "../mod-helpers.ts";

const checks = {
	"banned-word": { pattern: String.raw`\b(?:seams?|corpus)\b`, flags: "i" },
	semicolon: { pattern: ";", flags: "" },
};

/** The context the mod adds to the prompt after a main turn whose answer is `answer`. */
async function noteAfter(answer: string, turn: object = {}) {
	const { plugin, fire } = await loadMod("notes/reply-lint.js");
	writeFileSync(join(plugin, "prompt-lint.json"), JSON.stringify(checks));
	const $ = { fs: { read: async (file: string) => (await import("node:fs/promises")).readFile(file, "utf8") } };
	await Promise.all(fire("turn.complete", $, { answer, reason: "answer", ...turn }));
	const { addReplyNote } = await import(pathToFileURL(join(plugin, "hooks/notes/reply-lint.js")).href);
	return { first: addReplyNote({ text: "next" }).context, second: addReplyNote({ text: "again" }).context };
}

test("a main answer that breaks a wording rule adds one note naming each check to the next prompt", async () => {
	const { first, second } = await noteAfter("Done; see https://example.com for the seam.");
	assert.equal(first.length, 1);
	assert.match(first[0], /banned-word, semicolon, bare-url/);
	assert.equal(second, undefined);
});

test("an answer that breaks a rule only in code, quotes or links adds no note", async () => {
	const { first } = await noteAfter('Run `a; b` and "the seam", then read [docs](https://example.com).');
	assert.equal(first, undefined);
});

test("a subagent's answer adds no note", async () => {
	const { first } = await noteAfter("Done; ok.", { agentId: "a1" });
	assert.equal(first, undefined);
});
