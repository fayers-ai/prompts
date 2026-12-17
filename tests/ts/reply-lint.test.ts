import assert from "node:assert/strict";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterAll, test } from "vitest";
import { loadExtension } from "./helpers.ts";

const dir = mkdtempSync(join(tmpdir(), "reply-lint-"));
const checks = {
	"banned-word": { pattern: String.raw`\b(?:seams?|corpus)\b`, flags: "i" },
	semicolon: { pattern: ";", flags: "" },
	"non-ascii": { pattern: String.raw`[^\x00-\x7f]`, flags: "" },
	"agreeing-opener": {
		pattern: String.raw`^[^\w]*(?:you(?:'|\u2019)re (?:absolutely )?right|(?:good|great) catch|exactly\b|that was my mistake)`,
		flags: "i",
	},
	"fork-claim": { pattern: String.raw`\b(?:warm|cold) forks?\b|\bforks?\b[^.\n]{0,60}\b(?:opus|sonnet|warm|cold)\b`, flags: "i" },
};
writeFileSync(join(dir, "prompt-lint.json"), JSON.stringify(checks));
afterAll(() => rmSync(dir, { recursive: true }));

async function note(text: string, calls: string[] = []) {
	const ext = await loadExtension("llm-prompts/reply-lint", { agentDir: dir });
	await ext.fire("before_agent_start", { systemPrompt: "base" });
	for (const toolName of calls) await ext.fire("tool_call", { toolName, input: {} });
	await ext.fire("message_end", { message: { role: "assistant", content: [{ type: "text", text }] } });
	return (await ext.fire("before_agent_start", { systemPrompt: "base" }))?.message;
}

test("a reply with a bare URL gives a hidden note for the next turn", async () => {
	const message = await note("See https://example.com/page for details.");
	assert.equal(message.customType, "reply-lint");
	assert.equal(message.display, false);
	assert.match(message.content, /bare-url/);
});

test("a reply with a semicolon or a banned word gives a note naming each check", async () => {
	const message = await note("First part; a seam.");
	assert.match(message.content, /semicolon/);
	assert.match(message.content, /banned-word/);
});

test("the note is given once", async () => {
	const ext = await loadExtension("llm-prompts/reply-lint", { agentDir: dir });
	await ext.fire("message_end", { message: { role: "assistant", content: [{ type: "text", text: "a; b" }] } });
	assert.ok(await ext.fire("before_agent_start", {}));
	assert.equal(await ext.fire("before_agent_start", {}), undefined);
});

for (const text of [
	"See [the page](https://example.com/page).",
	"Run `a; b` and `https://example.com`.",
	"```\na; seam https://example.com\n```",
	"A plain reply \u2014 with a dash and an emoji \u{1F98A}.",
	'The word "seam" is banned.',
	"See <https://example.com>.",
]) {
	test(`no note for: ${JSON.stringify(text)}`, async () => assert.equal(await note(text), undefined));
}

test("a user message is not checked", async () => {
	const ext = await loadExtension("llm-prompts/reply-lint", { agentDir: dir });
	await ext.fire("message_end", { message: { role: "user", content: [{ type: "text", text: "a; b" }] } });
	assert.equal(await ext.fire("before_agent_start", {}), undefined);
});

for (const [text, phrase] of [
	["You're absolutely right, that was my mistake.", "You're absolutely right"],
	["You\u2019re right. Fixed it.", "You\u2019re right"],
	["\u{1F98A} You're right, fixed.", "You're right"],
	["Good catch, the test was wrong.", "Good catch"],
	["That was my mistake. I fixed it.", "That was my mistake"],
]) {
	test(`an agreeing opener gives a note naming it: ${text}`, async () => {
		const message = await note(text);
		assert.match(message.content, /agreeing-opener/);
		assert.ok(message.content.includes(phrase));
	});
}

for (const text of ["The test fails because the path is wrong. You're right about the path.", "Fixed the path in the test."]) {
	test(`no agreeing-opener note for: ${text}`, async () => assert.equal(await note(text), undefined));
}

test("the opener note says to record the correction as a setup failure", async () => {
	const message = await note("Exactly, I got it wrong.");
	assert.match(message.content, /agreeing-opener \("Exactly"\)/);
	assert.match(message.content, /setup failure/);
});

test("a reply claiming a fork's model with no fork_list call gives a note naming the missing read", async () => {
	const message = await note("They are warm forks copying main's model.");
	assert.match(message.content, /fork-claim/);
	assert.match(message.content, /fork_list/);
});

test("a reply that follows a fork_list call gives no fork note", async () => {
	assert.equal(await note("They are cold forks on opus.", ["fork_list"]), undefined);
});

test("a fork_list call in an earlier turn does not cover a later reply", async () => {
	const ext = await loadExtension("llm-prompts/reply-lint", { agentDir: dir });
	await ext.fire("tool_call", { toolName: "fork_list", input: {} });
	await ext.fire("before_agent_start", {});
	await ext.fire("message_end", { message: { role: "assistant", content: [{ type: "text", text: "The fork runs on opus." }] } });
	assert.match((await ext.fire("before_agent_start", {}))?.message.content, /fork-claim/);
});

test("a reply that names no fork model or state gets no fork note", async () => assert.equal(await note("The fork finished the review."), undefined));

test("the llm-prompts extension runs the reply-lint feature", async () => {
	const ext = await loadExtension("llm-prompts/index", { agentDir: dir });
	await ext.fire("before_agent_start", { systemPrompt: "base" });
	await ext.fire("message_end", { message: { role: "assistant", content: [{ type: "text", text: "See https://example.com/page now." }] } });
	const messages = (await ext.fire("before_agent_start", { systemPrompt: "base" }))?.message;
	assert.equal(messages.customType, "reply-lint");
});
