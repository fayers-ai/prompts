import assert from "node:assert/strict";
import { test } from "node:test";
import { SessionManager } from "@earendil-works/pi-coding-agent";
import { branchOf, latestOf, newestFirst } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/branch.ts";

const ENTRIES = 100_000;
const CALLS = 1_000;
const BUDGET_MS = 500;

function large() {
	const manager = SessionManager.inMemory();
	for (let index = 0; index < ENTRIES; index++) manager.appendMessage({ role: "user", content: `m${index}`, timestamp: 0 });
	manager.appendCompaction("summary", manager.getLeafId() as string, 0);
	for (let index = 0; index < 10; index++) manager.appendMessage({ role: "user", content: `tail${index}`, timestamp: 0 });
	return manager;
}

test("a warm branchOf on a large session returns the cached array without copying", () => {
	const manager = large();
	const first = branchOf(manager);
	assert.equal(first.length, ENTRIES + 11);
	assert.equal(branchOf(manager), first);
	const start = performance.now();
	for (let call = 0; call < CALLS; call++) branchOf(manager);
	const elapsed = performance.now() - start;
	assert.ok(elapsed < BUDGET_MS, `${CALLS} warm calls took ${elapsed.toFixed(1)} ms, over ${BUDGET_MS} ms`);
});

test("latestOf finds the newest match from the end without scanning the whole branch", () => {
	const manager = large();
	branchOf(manager);
	assert.equal(latestOf(manager, (entry) => entry.type === "compaction")?.type, "compaction");
	assert.equal(latestOf(manager, (entry) => entry.type === "label"), undefined);
	const start = performance.now();
	for (let call = 0; call < CALLS; call++) latestOf(manager, (entry) => entry.type === "compaction");
	const elapsed = performance.now() - start;
	assert.ok(elapsed < BUDGET_MS, `${CALLS} latestOf calls took ${elapsed.toFixed(1)} ms, over ${BUDGET_MS} ms`);
	assert.equal(newestFirst(manager).next().value?.type, "message");
});
