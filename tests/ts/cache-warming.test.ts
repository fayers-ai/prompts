import assert from "node:assert/strict";
import { afterEach, describe, test, vi } from "vitest";
import { forksAgentDir, loadExtension } from "./helpers.ts";

const REGISTRY = Symbol.for("pi-context.registry");
afterEach(() => {
	delete (globalThis as any)[REGISTRY];
	vi.useRealTimers();
});

const HOUR = 60 * 60 * 1000;

async function decide({ idleHours = 0, idle = true } = {}) {
	vi.useFakeTimers({ toFake: ["Date"], now: 0 });
	const ext = await loadExtension("llm-prompts/cache-warming");
	const ctx = ext.makeCtx({ isIdle: () => idle });
	await ext.fire("session_start", {}, ctx);
	vi.setSystemTime(idleHours * HOUR);
	return ext.fire("cache_warming_decision", { action: "stop" }, ctx);
}

describe("cache warming", () => {
	test("keeps pi's decision mid-run, but stops when idle with no fork run live", async () => {
		assert.equal(await decide({ idle: false }), undefined);
		vi.useRealTimers();
		assert.deepEqual(await decide(), { action: "stop" });
	});

	test("warms while a fork run is live, but not 2 hours after the last request", async () => {
		(globalThis as any)[REGISTRY] = { live: () => [{ name: "scan", state: "running" }] };
		assert.deepEqual(await decide(), { action: "warm" });
		vi.useRealTimers();
		assert.deepEqual(await decide({ idleHours: 2 }), { action: "stop" });
	});
});

describe("idle compaction before the cache expires", () => {
	const MODEL = { promptCache: { short: 300, long: 3600 } };
	async function settle({ tokens = 200000, forks = {}, retention = "", minutes = 0 } = {}) {
		vi.useFakeTimers({ toFake: ["Date", "setTimeout", "clearTimeout"], now: 0 });
		process.env.PI_CACHE_RETENTION = retention;
		const ext = await loadExtension("llm-prompts/cache-warming", { agentDir: forksAgentDir({ cacheCompactTokens: 150000, cacheCompactMinutes: minutes, ...forks }) });
		const ctx = ext.makeCtx({ model: MODEL, isIdle: () => true, getContextUsage: () => ({ tokens }) });
		await ext.fire("before_provider_request", { payload: {} }, ctx);
		await ext.fire("agent_settled", {}, ctx);
		return { ext, ctx, sent: () => ext.pi.sentMessages.length };
	}

	test("a 5 minute cache gets one compaction turn 270 seconds after the last request", async () => {
		const { sent } = await settle();
		vi.advanceTimersByTime(269_999);
		assert.equal(sent(), 0);
		vi.advanceTimersByTime(1);
		assert.equal(sent(), 1);
		vi.advanceTimersByTime(10 * HOUR);
		assert.equal(sent(), 1);
	});
	test("a context below the floor, or a floor of 0, gets nothing", async () => {
		for (const [tokens, floor] of [[149_999, 150000], [200000, 0]]) {
			const { sent } = await settle({ tokens, forks: { cacheCompactTokens: floor } });
			vi.advanceTimersByTime(HOUR);
			assert.equal(sent(), 0);
			vi.useRealTimers();
		}
	});

	test("15 minutes warms until slot 3, stops there, and compacts then", async () => {
		const { ext, ctx, sent } = await settle({ minutes: 15 });
		const decide = () => ext.fire("cache_warming_decision", { action: "stop" }, ctx);
		vi.advanceTimersByTime(270_000);
		assert.deepEqual(await decide(), { action: "warm" });
		vi.advanceTimersByTime(270_000);
		assert.deepEqual(await decide(), { action: "warm" });
		vi.advanceTimersByTime(270_000 - 1);
		assert.equal(sent(), 0);
		vi.advanceTimersByTime(1);
		assert.deepEqual(await decide(), { action: "stop" });
		assert.equal(sent(), 1);
	});

	test("a 1 hour cache gets its turn at 54 minutes", async () => {
		const { sent } = await settle({ retention: "long" });
		vi.advanceTimersByTime(54 * 60_000 - 1);
		assert.equal(sent(), 0);
		vi.advanceTimersByTime(1);
		assert.equal(sent(), 1);
	});

	test("input and turn_start cancel the timer", async () => {
		for (const event of ["input", "turn_start"]) {
			const { ext, ctx, sent } = await settle();
			await ext.fire(event, {}, ctx);
			vi.advanceTimersByTime(HOUR);
			assert.equal(sent(), 0);
			vi.useRealTimers();
		}
	});

	test("a pending message or a delegate gives no compaction turn, and a warm refresh does not move the deadline", async () => {
		const pending = await settle();
		(pending.ctx as any).hasPendingMessages = () => true;
		vi.advanceTimersByTime(HOUR);
		assert.equal(pending.sent(), 0);
		vi.useRealTimers();
		process.env.PI_CONTEXT_CHILD = "1";
		const delegate = await settle();
		delete process.env.PI_CONTEXT_CHILD;
		vi.advanceTimersByTime(HOUR);
		assert.equal(delegate.sent(), 0);
		vi.useRealTimers();
		const { ext, ctx, sent } = await settle();
		vi.advanceTimersByTime(200_000);
		await ext.fire("before_provider_request", { payload: { max_tokens: 1 } }, ctx);
		await ext.fire("agent_settled", {}, ctx);
		vi.advanceTimersByTime(69_999);
		assert.equal(sent(), 0);
		vi.advanceTimersByTime(1);
		assert.equal(sent(), 1);
	});
});
