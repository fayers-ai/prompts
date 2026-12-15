import assert from "node:assert/strict";
import { afterEach, describe, test, vi } from "vitest";
import { loadExtension } from "../helpers.ts";

afterEach(() => {
	delete process.env.PI_CONTEXT_CHILD;
	vi.useRealTimers();
});
const SEC = 1000;
const add = (id: string, at: number, owner = "session-id") => ({ type: "custom", customType: "scheduled-wakeup", data: { action: "add", wakeup: { id, at, prompt: `p-${id}`, owner } } });
const clear = (id: string) => ({ type: "custom", customType: "scheduled-wakeup", data: { action: "clear", id } });
async function start(branch: unknown[] = [], sessionId = "session-id", now = 0) {
	vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "Date"], now });
	const ext = await loadExtension("scheduled-wakeup/index");
	let current = branch;
	const ctx = ext.makeCtx({ sessionManager: { getSessionId: () => sessionId, getBranch: () => current } });
	await ext.fire("session_start", {}, ctx);
	return { ext, ctx, setBranch: (b: unknown[]) => (current = b) };
}
describe("scheduled wakeup", () => {
	test("fires the prompt as a follow-up that starts a turn", async () => {
		const { ext, ctx } = await start();
		await ext.callTool("schedule_wakeup", { delay_seconds: 120, prompt: "check CI" }, ctx);
		vi.advanceTimersByTime(119 * SEC);
		assert.equal(ext.pi.sentMessages.length, 0);
		vi.advanceTimersByTime(SEC);
		assert.deepEqual(ext.pi.sentMessages, [[{ customType: "scheduled-wakeup", content: "check CI", display: true }, { deliverAs: "followUp", triggerTurn: true }]]);
	});

	test("clamps the delay to 60-3600 seconds", async () => {
		const { ext, ctx } = await start();
		await ext.callTool("schedule_wakeup", { delay_seconds: 1, prompt: "short" }, ctx);
		await ext.callTool("schedule_wakeup", { delay_seconds: 99999, prompt: "long" }, ctx);
		vi.advanceTimersByTime(60 * SEC);
		assert.equal(ext.pi.sentMessages.length, 1);
		vi.advanceTimersByTime(3540 * SEC);
		assert.equal(ext.pi.sentMessages.length, 2);
	});

	test("refuses a wakeup past the pending cap", async () => {
		const { ext, ctx } = await start();
		for (let i = 0; i < 10; i++) await ext.callTool("schedule_wakeup", { delay_seconds: 60, prompt: `p${i}` }, ctx);
		await assert.rejects(ext.callTool("schedule_wakeup", { delay_seconds: 60, prompt: "one more" }, ctx), /already pending/);
	});

	test("an overdue wakeup fires once on restore", async () => {
		const { ext } = await start([add("a", 5 * SEC)], "session-id", 10_000 * SEC);
		vi.advanceTimersByTime(3600 * SEC);
		assert.equal(ext.pi.sentMessages.length, 1);
	});

	test("restore skips a parent's and other sessions' entries and cleared ones", async () => {
		const branch = [add("a", 60 * SEC), add("b", 60 * SEC, "other"), add("c", 60 * SEC), clear("c")];
		const { ext, ctx } = await start(branch);
		await ext.fire("session_start", {}, ext.makeCtx({ sessionManager: { getSessionId: () => "fork-id", getBranch: () => branch } }));
		vi.advanceTimersByTime(3600 * SEC);
		assert.equal(ext.pi.sentMessages.length, 0);
		await ext.fire("session_start", {}, ctx);
		vi.advanceTimersByTime(3600 * SEC);
		assert.deepEqual(ext.pi.sentMessages.map((m) => (m[0] as any).content), ["p-a"]);
	});

	test("a tree switch clears live timers and restores the new branch", async () => {
		const { ext, ctx, setBranch } = await start([add("a", 60 * SEC)]);
		setBranch([add("b", 120 * SEC)]);
		await ext.fire("session_tree", {}, ctx);
		vi.advanceTimersByTime(60 * SEC);
		assert.equal(ext.pi.sentMessages.length, 0);
		vi.advanceTimersByTime(60 * SEC);
		assert.deepEqual(ext.pi.sentMessages.map((m) => (m[0] as any).content), ["p-b"]);
	});

	test("schedule_wakeup cancel and /wakeups cancel stop wakeups and save clearing entries", async () => {
		const { ext, ctx } = await start([add("a", 60 * SEC)]);
		await ext.runCommand("wakeups", "", ctx);
		assert.match(ctx.notices.at(-1)![0], /^a .* p-a/);
		const result: any = await ext.callTool("schedule_wakeup", { delay_seconds: 60, prompt: "x" }, ctx);
		await ext.callTool("schedule_wakeup", { cancel: result.details.id }, ctx);
		await assert.rejects(ext.callTool("schedule_wakeup", { cancel: "missing" }, ctx), /No pending wakeup missing/);
		await ext.runCommand("wakeups", "cancel a", ctx);
		vi.advanceTimersByTime(3600 * SEC);
		assert.equal(ext.pi.sentMessages.length, 0);
		assert.deepEqual(ext.pi.appended.slice(-2).map((e) => (e[1] as any).action), ["clear", "clear"]);
	});

	test("one tool schedules and cancels wakeups", async () => {
		const { ext } = await start();
		assert.deepEqual(Object.keys(ext.tools), ["schedule_wakeup"]);
	});

	test("a delegate gets no wakeup tools", async () => {
		process.env.PI_CONTEXT_CHILD = "1";
		const ext = await loadExtension("scheduled-wakeup/index");
		assert.deepEqual(Object.keys(ext.tools), []);
	});
});
