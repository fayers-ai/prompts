import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { test } from "vitest";
import { loadExtension, tempDir, useEnv } from "../../helpers.ts";
import { addAsks } from "../asks.ts";

const agentDir = tempDir("fork-ask");
const cwd = addAsks(agentDir, tempDir("fork-ask-repo"), ["mine", "other"]);
const file = path.join(agentDir, "work", fs.readdirSync(path.join(agentDir, "work"))[0], "main-id.json");
useEnv({ PI_CODING_AGENT_DIR: agentDir, PI_CONTEXT_CHILD: "handshake", PI_CONTEXT_WORK_FILE: file, PI_CONTEXT_WORK_KEY: "mine" });

const rowsOf = () => JSON.parse(fs.readFileSync(file, "utf8")).rows as { key: string; status: string; links?: { ref: string }[] }[];

test("a fork staffing an ask links, unlinks, waits and finishes it, and cannot touch another ask or add one", async () => {
	const ext = await loadExtension("work", { agentDir });
	const ctx = ext.makeCtx({ cwd, sessionManager: { getSessionId: () => "fork-id", getBranch: () => [] } as any });
	const call = async (params: object) => (await ext.callTool("work", params, ctx)).content[0].text as string;
	await call({ action: "link", key: "mine", ref: "https://example.com/ticket/1", kind: "ticket" });
	assert.equal(rowsOf().find((row) => row.key === "mine")!.links?.length, 1);
	await call({ action: "unlink", key: "mine", ref: "https://example.com/ticket/1" });
	assert.equal(rowsOf().find((row) => row.key === "mine")!.links, undefined);
	await assert.rejects(call({ action: "wait", key: "mine" }), /only wait on pr/);
	const stored = JSON.parse(fs.readFileSync(file, "utf8"));
	stored.rows[0].links = [{ ref: "o/r#1", kind: "pr", state: "open" }];
	fs.writeFileSync(file, JSON.stringify(stored));
	await call({ action: "wait", key: "mine", on: "pr" });
	assert.equal(rowsOf().find((row) => row.key === "mine")!.status, "waiting");
	await assert.rejects(call({ action: "done", key: "mine" }), /open PRs/);
	await call({ action: "unlink", key: "mine", ref: "o/r#1", kind: "pr" });
	await assert.rejects(call({ action: "done", key: "other" }), /only its own ask mine/);
	await assert.rejects(call({ action: "add", key: "new", text: "x" }), /only link, unlink, wait or done/);
	await call({ action: "done", key: "mine" });
	assert.equal(rowsOf().find((row) => row.key === "mine")!.status, "done");
	assert.equal(rowsOf().find((row) => row.key === "other")!.status, "doing");
});
