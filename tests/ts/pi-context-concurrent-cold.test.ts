import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { expect, test, vi } from "vitest";
import { tempDir } from "./helpers.ts";
import { runDelegate } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/forks/delegate.ts";
import { RpcChild } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/runner.ts";
import { ROLES } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/roles.ts";

/** A stand-in for a pi child: it takes a prompt, then streams one assistant message and settles. */
const CHILD = `
const rl = require("node:readline").createInterface({ input: process.stdin });
const send = (record) => process.stdout.write(JSON.stringify(record) + "\\n");
rl.on("line", (line) => {
	const { id, type } = JSON.parse(line);
	if (type === "prompt") {
		send({ type: "response", id, success: true, data: {} });
		setTimeout(() => {
			send({ type: "message_end", message: { role: "assistant", content: [], usage: { input: 1, output: 1, cacheRead: 0, cacheWrite: 1 } } });
			send({ type: "agent_settled" });
		}, 300);
	} else send({ type: "response", id, success: true, data: { text: process.cwd() } });
});
`;

test("two cold delegates started at once in different directories share one warm-up and keep their own directories", async () => {
	const work = fs.realpathSync(tempDir("concurrent-cold"));
	const script = path.join(work, "child.cjs");
	fs.writeFileSync(script, CHILD);
	const pi = { getThinkingLevel: () => "off", getAllTools: () => [], getActiveTools: () => [], getSettings: () => ({}), events: { emit: () => undefined } };
	const ctx = { model: { provider: "p", id: "m" }, cwd: work, hasUI: false, getSystemPrompt: () => "", sessionManager: { getHeader: () => undefined, getSessionId: () => "s", getSessionFile: () => undefined } };
	const run = (dir: string) => {
		const cwd = path.join(work, dir);
		fs.mkdirSync(cwd);
		const waits: boolean[] = [];
		const done = runDelegate(pi as never, ctx as never, {
			role: ROLES.reader,
			mode: "cold",
			name: dir,
			message: "hi",
			command: [process.execPath, script],
			model: "p/m",
			cwd,
			files: path.join(work, `files-${dir}`),
			onWarmup: (waiting: boolean) => waits.push(waiting),
		} as never);
		return { waits, done };
	};
	const [a, b] = [run("a"), run("b")];
	const [ra, rb] = await Promise.all([a.done, b.done]);
	assert.equal(fs.realpathSync(ra.text), path.join(work, "a"), "delegate a keeps its own directory");
	assert.equal(fs.realpathSync(rb.text), path.join(work, "b"), "delegate b keeps its own directory");
	const waited = [a.waits, b.waits].filter((waits) => waits.includes(true));
	assert.equal(waited.length, 1, "exactly one of the two waits for the other's warm-up");
});

test("a delegate passes the fork settings' total quota and thread count to its child", async () => {
	const work = fs.realpathSync(tempDir("fork-limits"));
	const script = path.join(work, "child.cjs");
	fs.writeFileSync(script, CHILD);
	const settings = { llmPrompts: { forks: { totalCpuQuota: "700%", threads: 3 } } };
	const pi = { getThinkingLevel: () => "off", getAllTools: () => [], getActiveTools: () => [], getSettings: () => settings, events: { emit: () => undefined } };
	const ctx = { model: { provider: "p", id: "m" }, cwd: work, hasUI: false, getSystemPrompt: () => "", sessionManager: { getHeader: () => undefined, getSessionId: () => "s", getSessionFile: () => undefined } };
	const start = vi.spyOn(RpcChild, "start");
	try {
		await runDelegate(pi as never, ctx as never, { role: ROLES.reader, mode: "cold", name: "limits", message: "hi", command: [process.execPath, script], model: "p/m", cwd: work, files: path.join(work, "files") } as never);
		const options = start.mock.calls[0][0] as { limits: { totalCpuQuota?: string }; env: Record<string, string> };
		assert.equal(options.limits.totalCpuQuota, "700%");
		expect(options.env.OMP_NUM_THREADS).toBe(process.env.OMP_NUM_THREADS ?? "3");
		expect(options.env.MKL_NUM_THREADS).toBe(process.env.MKL_NUM_THREADS ?? "3");
	} finally {
		start.mockRestore();
	}
});
