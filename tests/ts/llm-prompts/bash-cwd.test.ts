import assert from "node:assert/strict";
import fs from "node:fs";
import { join } from "node:path";
import { afterAll, test } from "vitest";
import { loadExtension, restoreMocks, tempDir } from "../helpers.ts";

const root = fs.realpathSync(tempDir("bash-cwd"));
fs.mkdirSync(join(root, "session", "sub"), { recursive: true });
fs.mkdirSync(join(root, "elsewhere"));
const session = join(root, "session");

async function load(extra: Record<string, unknown> = {}) {
	const ext = await loadExtension("llm-prompts/shell/bash-cwd", { agentDir: join(root, "agent"), ctx: { cwd: session, ...extra } });
	await ext.fire("session_start", { type: "session_start", reason: "startup" });
	return ext;
}

const branch = (...entries: object[]) => ({ getSessionId: () => "s", getSessionFile: () => join(session, "s.jsonl"), getCustomSessionDir: () => undefined, getBranch: () => entries });
const textOf = (result: any): string => result.content.map((part: any) => part.text).join("");

afterAll(restoreMocks);

test("a cd in bash persists to the next call", async () => {
	const ext = await load();
	await ext.callTool("bash", { command: "cd sub" });
	const result = await ext.callTool("bash", { command: "pwd" });
	assert.match(textOf(result), new RegExp(`^${join(session, "sub")}\\n`));
});

test("a failing command keeps the cd and its exit code", async () => {
	const ext = await load();
	const failed = await ext.callTool("bash", { command: "cd sub; exit 3" });
	assert.equal(failed.isError, true);
	assert.match(textOf(failed), /Command exited with code 3/);
	assert.match(textOf(await ext.callTool("bash", { command: "pwd" })), new RegExp(`^${join(session, "sub")}\\n`));
});

test("a cd outside the session directory resets and names change_dir", async () => {
	const ext = await load();
	const result = await ext.callTool("bash", { command: "cd ../elsewhere" });
	assert.match(textOf(result), new RegExp(`\\[cwd: ${session}\\].*change_dir`));
	assert.match(textOf(await ext.callTool("bash", { command: "pwd" })), new RegExp(`^${session}\\n`));
});

test("the cwd note shows only when the directory changes", async () => {
	const ext = await load();
	assert.doesNotMatch(textOf(await ext.callTool("bash", { command: "echo hi" })), /\[cwd:/);
	assert.match(textOf(await ext.callTool("bash", { command: "cd sub" })), new RegExp(`\\[cwd: ${join(session, "sub")}\\]`));
	assert.doesNotMatch(textOf(await ext.callTool("bash", { command: "pwd" })), /\[cwd:/);
});

test("a timed out command keeps the old directory", async () => {
	const ext = await load();
	await assert.rejects(ext.callTool("bash", { command: "cd sub; sleep 5", timeout: 1 }), /timed out/);
	assert.match(textOf(await ext.callTool("bash", { command: "pwd" })), new RegExp(`^${session}\\n`));
});

test("relative file tools follow the cd", async () => {
	const ext = await load();
	await ext.callTool("bash", { command: "cd sub" });
	await ext.callTool("write", { path: "f.txt", content: "hello" });
	assert.equal(fs.readFileSync(join(session, "sub", "f.txt"), "utf8"), "hello");
	assert.match(textOf(await ext.callTool("read", { path: "f.txt" })), /hello/);
});

test("the process tool starts in the tracked directory", async () => {
	const ext = await load();
	await ext.callTool("bash", { command: "cd sub" });
	const input: Record<string, unknown> = { action: "start", command: "pwd" };
	await ext.fire("tool_call", { type: "tool_call", toolName: "process", input });
	assert.equal(input.cwd, join(session, "sub"));
	const given: Record<string, unknown> = { action: "start", command: "pwd", cwd: "/tmp" };
	await ext.fire("tool_call", { type: "tool_call", toolName: "process", input: given });
	assert.equal(given.cwd, "/tmp");
	const listed: Record<string, unknown> = { action: "list" };
	await ext.fire("tool_call", { type: "tool_call", toolName: "process", input: listed });
	assert.equal(listed.cwd, undefined);
});

test("a cd is saved and restored with the session", async () => {
	const ext = await load();
	await ext.callTool("bash", { command: "cd sub" });
	assert.deepEqual(ext.pi.appended, [["bash-cwd", { cwd: join(session, "sub") }]]);
	const entry = (cwd: string) => ({ type: "custom", customType: "bash-cwd", data: { cwd } });
	const restored = await load({ sessionManager: branch(entry(join(session, "sub"))) });
	assert.match(textOf(await restored.callTool("bash", { command: "pwd" })), new RegExp(`^${join(session, "sub")}\\n`));
	const outside = await load({ sessionManager: branch(entry(join(root, "elsewhere"))) });
	assert.match(textOf(await outside.callTool("bash", { command: "pwd" })), new RegExp(`^${session}\\n`));
	const missing = await load({ sessionManager: branch(entry(join(session, "gone"))) });
	assert.match(textOf(await missing.callTool("bash", { command: "pwd" })), new RegExp(`^${session}\\n`));
});

test("a directory from shell_dirs is allowed too", async () => {
	fs.mkdirSync(join(root, "agent", "pi-context"), { recursive: true });
	fs.writeFileSync(join(root, "agent", "pi-context", "forks.json"), JSON.stringify({ shellDirs: [join(root, "elsewhere")] }));
	try {
		const ext = await load();
		const result = await ext.callTool("bash", { command: "cd ../elsewhere" });
		assert.doesNotMatch(textOf(result), /change_dir/);
		assert.match(textOf(await ext.callTool("bash", { command: "pwd" })), new RegExp(`^${join(root, "elsewhere")}\\n`));
	} finally {
		fs.rmSync(join(root, "agent", "pi-context"), { recursive: true });
	}
});
