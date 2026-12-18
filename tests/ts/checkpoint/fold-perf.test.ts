import assert from "node:assert/strict";
import { test } from "vitest";
import { SessionManager } from "@earendil-works/pi-coding-agent";
import { forksAgentDir, loadExtension } from "../helpers.ts";

const ENTRIES = 100_000;
const FOLDED = 150;
const MAX_LOOKUPS = ENTRIES * 5;

test("applying a rewind's context edits on a long branch takes time by folded entries, not folded entries times branch length", async () => {
	const manager = SessionManager.inMemory();
	for (let index = 0; index < ENTRIES; index++) manager.appendMessage({ role: "user", content: `m${index}`, timestamp: 0 });
	const assistant = (id: string, args: object) =>
		manager.appendMessage({ role: "assistant", content: [{ type: "toolCall", id, name: id.startsWith("cp") ? "checkpoint" : "read", arguments: args }], timestamp: 0 } as any);
	const toolResult = (id: string, name: string, details?: object) =>
		manager.appendMessage({ role: "toolResult", toolCallId: id, toolName: name, content: [{ type: "text", text: "out" }], details, isError: false, timestamp: 0 } as any);
	assistant("cp1", { action: "mark" });
	toolResult("cp1", "checkpoint", { action: "mark", name: "a" });
	for (let index = 0; index < FOLDED / 2; index++) {
		assistant(`c${index}`, { path: "x" });
		toolResult(`c${index}`, "read");
	}
	const messageEntryId = assistant("cp2", { action: "rewind" });
	const resultId = toolResult("cp2", "checkpoint", { action: "rewind", target: "a", mode: "summary", summary: "S" });
	const ext = await loadExtension("checkpoint", { agentDir: forksAgentDir(), pi: { getSettings: () => ({}) } });
	const rewind = (manager.getEntry(resultId) as any).message;
	const out = await ext.fire("turn_end", { toolResults: [rewind], toolResultEntryIds: [resultId], messageEntryId, entries: [] }, ext.makeCtx({ sessionManager: manager as any }));
	const edits = out.entries.filter((entry: any) => entry.type === "context_edit");
	assert.ok(edits.length >= FOLDED, `the rewind folds ${edits.length} entries`);
	const byId = (manager as any).byId as Map<string, unknown>;
	const originalGet = byId.get.bind(byId);
	let lookups = 0;
	byId.get = (id: string) => (lookups++, originalGet(id));
	for (const edit of edits) manager.appendContextEdit(edit.targetId, edit.replacement);
	byId.get = originalGet;
	assert.ok(lookups < MAX_LOOKUPS, `${edits.length} context edits made ${lookups} entry lookups, over ${MAX_LOOKUPS}`);
	assert.throws(() => manager.appendContextEdit("missing", null), /not found/);
	manager.branch(manager.getEntries()[0]!.id);
	assert.throws(() => manager.appendContextEdit(messageEntryId, null), /not on the active branch/);
});
