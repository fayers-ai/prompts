import assert from "node:assert/strict";
import { test } from "node:test";
import { SessionManager } from "@earendil-works/pi-coding-agent";
import { findSeen, giveOnce } from "../../../src/llm_prompts/prompts/pi/extensions/pi-context/seen/text.ts";

const user = (manager: SessionManager, text: string) => manager.appendMessage({ role: "user", content: text, timestamp: 0 });

test("findSeen returns the entry id of a custom message that holds the text", () => {
	const manager = SessionManager.inMemory();
	user(manager, "hello");
	const id = manager.appendCustomMessageEntry("note", "the afk skill text", true);
	assert.equal(findSeen(manager, "the afk skill text"), id);
	assert.equal(findSeen(manager, "another text"), undefined);
});

test("findSeen sees text in a full read result and in a skill message, not in an unrelated text", () => {
	const manager = SessionManager.inMemory();
	manager.appendMessage({ role: "user", content: '<skill name="afk" location="/x">\nbody line\n</skill>', timestamp: 0 });
	const read = manager.appendMessage({ role: "toolResult", toolCallId: "1", toolName: "read", content: [{ type: "text", text: "---\nname: x\n---\nfull file text\nsecond line" }], isError: false, timestamp: 0 });
	assert.equal(findSeen(manager, "full file text\nsecond line"), read);
	assert.equal(findSeen(manager, "full file text\nthird line"), undefined);
	assert.ok(findSeen(manager, "body line"));
});

test("findSeen ignores line endings and edge whitespace", () => {
	const manager = SessionManager.inMemory();
	const id = user(manager, "one\r\ntwo\r\n");
	assert.equal(findSeen(manager, "\n one\ntwo "), id);
});

test("findSeen does not see text on a sibling branch", () => {
	const manager = SessionManager.inMemory();
	const root = user(manager, "root");
	user(manager, "only here");
	manager.branch(root);
	user(manager, "other");
	assert.equal(findSeen(manager, "only here"), undefined);
});

test("findSeen loses text that compaction dropped and keeps text it kept", () => {
	const manager = SessionManager.inMemory();
	user(manager, "old text");
	const kept = user(manager, "kept text");
	manager.appendCompaction("summary", kept, 1);
	assert.equal(findSeen(manager, "old text"), undefined);
	assert.equal(findSeen(manager, "kept text"), kept);
});

test("findSeen loses text removed by a context edit", () => {
	const manager = SessionManager.inMemory();
	const id = user(manager, "removed text");
	user(manager, "later");
	manager.appendContextEdit(id, null);
	assert.equal(findSeen(manager, "removed text"), undefined);
});

test("giveOnce returns the text when unseen and the pointer once it is in context", () => {
	const manager = SessionManager.inMemory();
	const given = { text: "the block", pointer: (id: string) => `see ${id}` };
	assert.equal(giveOnce(manager, given), "the block");
	const id = user(manager, "the block");
	assert.equal(giveOnce(manager, given), `see ${id}`);
});
