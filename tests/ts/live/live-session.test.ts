import assert from "node:assert/strict";
import fs from "node:fs";
import { join } from "node:path";
import { afterEach, describe, test } from "vitest";
import { loadExtension, restoreMocks, tempDir } from "../helpers.ts";

afterEach(restoreMocks);

const setup = async (ctxOverrides: Record<string, any> = {}) => {
	const agentDir = tempDir("live-session-");
	const file = join(agentDir, "live-sessions", `${process.pid}.json`);
	const sessionManager = { getSessionId: () => "sid-1", getSessionFile: () => "/s/a.jsonl" as string | undefined };
	const ext = await loadExtension("live-session/index", { agentDir, ctx: { cwd: "/work", sessionManager, ...ctxOverrides } });
	const read = () => JSON.parse(fs.readFileSync(file, "utf8"));
	return { ext, file, read, sessionManager };
};

describe("live-session", () => {
	test("registers a UI session on start and tracks busy and idle", async () => {
		const { ext, file, read } = await setup();
		await ext.fire("session_start", { type: "session_start", reason: "startup" });
		const first = read();
		assert.equal(first.pid, process.pid);
		assert.equal(first.sessionId, "sid-1");
		assert.equal(first.sessionFile, "/s/a.jsonl");
		assert.equal(first.cwd, "/work");
		assert.equal(first.status, "idle");
		assert.equal(typeof first.statusUpdatedAt, "number");
		if (fs.existsSync("/proc/self")) assert.match(first.procStart, /^\d+$/);
		await ext.fire("agent_start", { type: "agent_start" });
		assert.equal(read().status, "busy");
		await ext.fire("agent_settled", { type: "agent_settled" });
		assert.equal(read().status, "idle");
		await ext.fire("session_shutdown", { type: "session_shutdown", reason: "quit" });
		assert.equal(fs.existsSync(file), false);
	});

	test("records the session name and omits a missing file", async () => {
		const { ext, read, sessionManager } = await setup();
		sessionManager.getSessionFile = () => undefined;
		await ext.fire("session_start", { type: "session_start", reason: "startup" });
		assert.equal("sessionFile" in read(), false);
		assert.equal("name" in read(), false);
		ext.pi.getSessionName = () => "my name";
		await ext.fire("session_info_changed", { type: "session_info_changed", name: "my name" });
		assert.equal(read().name, "my name");
	});

	test("writes nothing in rpc mode", async () => {
		const { ext, file } = await setup({ mode: "rpc" });
		await ext.fire("session_start", { type: "session_start", reason: "startup" });
		assert.equal(fs.existsSync(file), false);
	});

	test("swallows a write error", async () => {
		const { ext, file } = await setup();
		fs.mkdirSync(join(file, "..", ".."), { recursive: true });
		fs.writeFileSync(join(file, ".."), "not a directory");
		await ext.fire("session_start", { type: "session_start", reason: "startup" });
		assert.equal(fs.existsSync(file), false);
	});
});
