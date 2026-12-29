import assert from "node:assert/strict";
import { test } from "vitest";
import { SessionManager } from "@earendil-works/pi-coding-agent";
import { branchOf } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/branch.ts";

function counted() {
	const manager = SessionManager.inMemory();
	const calls = { branch: 0 };
	const getBranch = manager.getBranch.bind(manager);
	manager.getBranch = (fromId?: string) => (calls.branch++, getBranch(fromId));
	const add = (text: string) => manager.appendMessage({ role: "user", content: text, timestamp: 0 });
	return { manager, calls, add };
}

const texts = (entries: readonly object[]) => entries.map((entry) => (entry as { message?: { content?: unknown } }).message?.content);

test("branchOf walks the session once and extends the cached branch as entries are added", () => {
	const { manager, calls, add } = counted();
	add("a");
	add("b");
	assert.deepEqual(texts(branchOf(manager)), ["a", "b"]);
	assert.deepEqual(texts(branchOf(manager)), ["a", "b"]);
	add("c");
	assert.deepEqual(texts(branchOf(manager)), ["a", "b", "c"]);
	assert.equal(calls.branch, 0);
	assert.deepEqual(branchOf(manager), manager.getBranch());
});

test("branchOf follows a leaf moved to an earlier entry", () => {
	const { manager, add } = counted();
	const a = add("a");
	add("b");
	branchOf(manager);
	manager.branch(a);
	add("c");
	assert.deepEqual(texts(branchOf(manager)), ["a", "c"]);
});

test("branchOf follows a leaf moved with no new entry", () => {
	const { manager, add } = counted();
	const a = add("a");
	add("b");
	branchOf(manager);
	manager.branch(a);
	assert.deepEqual(texts(branchOf(manager)), ["a"]);
});

test("the cache starts again after a new session on the same manager", () => {
	const { manager, add } = counted();
	add("a");
	branchOf(manager);
	manager.newSession();
	add("b");
	assert.deepEqual(texts(branchOf(manager)), ["b"]);
});
