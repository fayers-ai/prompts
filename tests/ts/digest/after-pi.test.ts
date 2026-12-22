import "../helpers.ts";
import assert from "node:assert/strict";
import { describe, test } from "vitest";
import { DIGEST_TYPE } from "../../../src/llm_prompts/prompts/pi/extensions/pi-context/compact/digest.ts";
import { loadExtension } from "../helpers.ts";

const msg = (id: string, role: string, text: string) => ({ id, type: "message", message: { role, content: text } });

const compacted = async (branch: any[], summary = "pi summary", willRetry = false) => {
	const ext = await loadExtension("compact-now", { ctx: { sessionManager: { getBranch: () => branch } } });
	await ext.fire("session_compact", { compactionEntry: { summary, firstKeptEntryId: "kept" }, fromExtension: false, reason: "threshold", willRetry });
	return ext.pi.sentMessages;
};

describe("digest after pi's own compaction", () => {
	test("sends the earlier chat text as a hidden message that starts no turn", async () => {
		const sent = await compacted([msg("u1", "user", "fix it"), msg("a1", "assistant", "on it"), { id: "kept", type: "message", message: { role: "user", content: "later" } }, { id: "c", type: "compaction", firstKeptEntryId: "kept" }]);
		assert.deepEqual(sent, [[{ customType: DIGEST_TYPE, content: "## Earlier chat (text only)\n\nThis text comes from before the kept messages above.\n\nuser: fix it\n\nassistant: on it", display: false }, { triggerTurn: false }]]);
	});

	test("sends nothing when the summary already holds the digest", async () => {
		assert.deepEqual(await compacted([msg("u1", "user", "fix it"), { id: "kept", type: "message" }], "s\n\n## Earlier chat (text only)\n\nuser: x"), []);
	});

	test("sends nothing when there is no chat text", async () => {
		assert.deepEqual(await compacted([{ id: "t", type: "message", message: { role: "toolResult", content: "out" } }, { id: "kept", type: "message" }]), []);
	});

	test("keeps the text of the digest a previous compaction sent", async () => {
		const old = { id: "d", type: "custom_message", customType: DIGEST_TYPE, content: "## Earlier chat (text only)\n\nuser: old ask" };
		const sent = await compacted([{ id: "c0", type: "compaction" }, old, msg("u1", "user", "new ask"), { id: "kept", type: "message" }]);
		assert.equal((sent[0]![0] as any).content, "## Earlier chat (text only)\n\nThis text comes from before the kept messages above.\n\nuser: old ask\n\nuser: new ask");
	});

	test("steers the digest into the retry after an overflow compaction", async () => {
		const sent = await compacted([msg("u1", "user", "fix it"), { id: "kept", type: "message" }], "pi summary", true);
		assert.deepEqual(sent[0]![1], { deliverAs: "steer" });
	});

	test("includes the region the earlier compaction kept", async () => {
		const sent = await compacted([msg("k0", "user", "kept ask"), { id: "c0", type: "compaction", firstKeptEntryId: "k0" }, msg("u1", "user", "new ask"), { id: "kept", type: "message" }]);
		assert.match((sent[0]![0] as any).content, /user: kept ask\n\nuser: new ask$/);
	});

	test("keeps the previous digest first when the new kept entry lies inside the previous kept region", async () => {
		const old = { id: "d", type: "custom_message", customType: DIGEST_TYPE, content: "## Earlier chat (text only)\n\nuser: old ask" };
		const sent = await compacted([msg("k0", "user", "dropped kept"), { id: "kept", type: "message" }, { id: "c0", type: "compaction", firstKeptEntryId: "k0" }, old, msg("u1", "user", "new ask")]);
		assert.match((sent[0]![0] as any).content, /user: old ask\n\nuser: dropped kept$/);
	});

	test("puts the previous digest before the kept region text", async () => {
		const old = { id: "d", type: "custom_message", customType: DIGEST_TYPE, content: "## Earlier chat (text only)\n\nuser: old ask" };
		const sent = await compacted([msg("k0", "user", "kept ask"), { id: "c0", type: "compaction", firstKeptEntryId: "k0" }, old, msg("u1", "user", "new ask"), { id: "kept", type: "message" }]);
		assert.match((sent[0]![0] as any).content, /user: old ask\n\nuser: kept ask\n\nuser: new ask$/);
	});

	test("truncates the line that crosses the cap and keeps its end", async () => {
		const big = `${"x".repeat(40000)}END`;
		const sent = await compacted([msg("u0", "user", "old"), msg("u1", "user", big), { id: "kept", type: "message" }]);
		const content = (sent[0]![0] as any).content as string;
		assert.ok(content.endsWith("END") && content.length < 12000 && !content.includes("old"));
	});
});
