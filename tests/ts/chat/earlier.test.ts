import assert from "node:assert/strict";
import { afterAll, test } from "vitest";
import { loadExtension, restoreMocks } from "../helpers.ts";

afterAll(restoreMocks);

const msg = (id: string, role: string, text: string) => ({ id, type: "message", message: { role, content: [{ type: "text", text }] } });

async function open(branch: unknown[]) {
	const ext = await loadExtension("llm-prompts/chat/earlier", { ctx: { sessionManager: { getBranch: () => branch } } });
	let component: any;
	ext.ctx.ui.custom = (async (factory: any) => {
		component = factory({ terminal: { rows: 30 } }, { fg: (_c: string, t: string) => t, bold: (t: string) => t }, { matches: () => false }, () => {});
	}) as any;
	await ext.runCommand("earlier", "");
	return { ext, lines: component ? (component.render(80) as string[]) : undefined };
}

test("/earlier lists the user and assistant messages before the kept range of the last compaction", async () => {
	const branch = [
		msg("1", "user", "first question"),
		msg("2", "assistant", "first answer"),
		{ id: "3", type: "message", message: { role: "toolResult", content: [{ type: "text", text: "noise" }] } },
		msg("4", "user", "kept question"),
		{ id: "5", type: "compaction", summary: "s", firstKeptEntryId: "4" },
		msg("6", "user", "later"),
	];
	const { lines } = await open(branch);
	const text = lines!.join("\n");
	assert.match(text, /first question/);
	assert.match(text, /first answer/);
	assert.doesNotMatch(text, /noise|kept question|later/);
});

test("/earlier says so when the session has no compaction", async () => {
	const { ext, lines } = await open([msg("1", "user", "hi")]);
	assert.equal(lines, undefined);
	assert.match(ext.ctx.notices[0][0], /No earlier messages/);
});

test("/earlier adds nothing to the session", async () => {
	const { ext } = await open([msg("1", "user", "a"), { id: "2", type: "compaction", summary: "s", firstKeptEntryId: "3" }, msg("3", "user", "b")]);
	assert.deepEqual(ext.pi.sent, []);
	assert.deepEqual(ext.pi.appended, []);
});
