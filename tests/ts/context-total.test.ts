import assert from "node:assert/strict";
import fs from "node:fs";
import { join } from "node:path";
import { afterAll, beforeEach, describe, test, vi } from "vitest";
import { loadExtension, makeEvents, restoreMocks, useMemoryFs } from "./helpers.ts";
import { BYTES_PER_TOKEN } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/tokens.ts";

const line = (entry: object) => JSON.stringify(entry) + "\n";
const usage = (total: number) => ({ input: 1, output: 1, cacheRead: 0, cacheWrite: 0, totalTokens: total });
const assistant = (total: number, stopReason = "stop") =>
	line({ type: "message", message: { role: "assistant", provider: "prov", model: "mod", stopReason, usage: usage(total) } });
const toolResult = (text: string) => line({ type: "message", message: { role: "toolResult", text } });

const costed = (cost: number, kind = "assistant", stopReason = "stop") => {
	const used = { input: 10, output: 5, cacheRead: 3, cacheWrite: 2, cost: { total: cost } };
	return kind === "usage"
		? line({ type: "usage", provider: "p", model: "m", usage: used })
		: line({ type: "message", message: { role: kind, stopReason, usage: used } });
};

const node = (label: string, state: string, tokens: number | null, contextWindow: number | null, percent: number | null) => ({
	sessionId: label,
	label,
	definition: "worker",
	state,
	tokens,
	contextWindow,
	percent,
});

const memory = useMemoryFs();
const dir = memory.root;
const { write: writeFileSync, append: appendFileSync } = memory;

let ext: Awaited<ReturnType<typeof loadExtension>>;
let scan: any;
const session = () => join(dir, "session.jsonl");
const read = (file = session(), target = scan) => ext.module.readNew(target, file);

beforeEach(async () => {
	ext = await loadExtension("context-total", { agentDir: join(dir, "agent") });
	scan = ext.module.createScan("owner");
});
afterAll(restoreMocks);

test("context estimate is the last usage plus trailing bytes, ignoring failed replies until compaction", async () => {
	const trailing = toolResult("\u00e9\u4e2d".repeat(50));
	writeFileSync(session(), assistant(1000) + assistant(9000, "aborted") + assistant(9000, "error") + trailing);
	await read();
	const trailingBytes = 2 * assistant(9000, "error").length + Buffer.byteLength(trailing);
	assert.equal(ext.module.scanTokens(scan), 1000 + Math.ceil(trailingBytes / BYTES_PER_TOKEN));
	appendFileSync(session(), line({ type: "compaction", summary: "s" }));
	await read();
	assert.equal(ext.module.scanTokens(scan), null);
	appendFileSync(session(), assistant(500));
	await read();
	assert.equal(ext.module.scanTokens(scan), 500);
});

test("billed totals sum the tokens and cost of every usage-bearing entry, including failed replies and tools", async () => {
	writeFileSync(session(), costed(1.5) + costed(0.25, "assistant", "aborted") + costed(0.125, "toolResult") + costed(0.0625, "usage") + toolResult("no usage here"));
	await read();
	assert.deepEqual(ext.module.scanUsage(scan), { tokens: 4 * 20, cost: 1.9375 });
});

test("a half-written line waits and a shrunken file restarts", async () => {
	const full = assistant(5000);
	const half = full.length / 2;
	const tokens = async () => (await read(), ext.module.scanTokens(scan));
	writeFileSync(session(), assistant(1000) + full.slice(0, half));
	assert.equal(await tokens(), 1000);
	appendFileSync(session(), full.slice(half));
	assert.equal(await tokens(), 5000);
	writeFileSync(session(), assistant(200));
	assert.equal(await tokens(), 200);
});

test("sampling reads live children and counts every child's billed usage in the tree", async () => {
	writeFileSync(join(dir, "c1.jsonl"), costed(2.0) + assistant(2000));
	writeFileSync(join(dir, "f1.jsonl"), costed(0.5));
	writeFileSync(session(), costed(1.0));
	await read();
	const child = (id: string, done: boolean) => ({ sessionId: id, sessionPath: join(dir, `${id}.jsonl`), label: id, definition: "worker", done, usage: done ? { tokens: 400, contextWindow: 1000, percent: 40 } : undefined });
	scan.children.set("c1", child("c1", false));
	scan.children.set("f1", child("f1", true));
	const { tree, session: lead, nodes } = await ext.module.sampleChildren(scan, new Map(), { windowOf: () => 10000 });
	assert.deepEqual(nodes.map((n: any) => [n.sessionId, n.state, n.tokens, n.contextWindow]), [["c1", "live", 2000, 10000], ["f1", "finished", 400, 1000]]);
	assert.deepEqual(lead, { tokens: 20, cost: 1.0 });
	assert.deepEqual(tree, { tokens: 20 + 20 + 2000 + 20, cost: 3.5 });
});

test("a finished child is read once, then never again", async () => {
	writeFileSync(join(dir, "f1.jsonl"), costed(0.5));
	scan.children.set("f1", { sessionId: "f1", sessionPath: join(dir, "f1.jsonl"), label: "f1", definition: "worker", done: true });
	const scans = new Map();
	assert.equal((await ext.module.sampleChildren(scan, scans)).tree.cost, 0.5);
	appendFileSync(join(dir, "f1.jsonl"), costed(2.0));
	assert.equal((await ext.module.sampleChildren(scan, scans)).tree.cost, 0.5);
});

test("a finished child that goes live again is read again", async () => {
	writeFileSync(join(dir, "f1.jsonl"), costed(0.5));
	const child = { sessionId: "f1", sessionPath: join(dir, "f1.jsonl"), label: "f1", definition: "worker", done: true };
	scan.children.set("f1", child);
	const scans = new Map();
	await ext.module.sampleChildren(scan, scans);
	scan.children.set("f1", { ...child, done: false });
	appendFileSync(join(dir, "f1.jsonl"), costed(2.0));
	assert.equal((await ext.module.sampleChildren(scan, scans)).tree.cost, 2.5);
});

test("fork runs become children whose seed cost before the fork started is not counted", async () => {
	const startedAt = Date.parse("2026-01-02T00:00:00Z");
	const stamped = (cost: number, timestamp: string) => line({ ...JSON.parse(costed(cost)), timestamp });
	writeFileSync(join(dir, "f", "seed.jsonl"), stamped(5, "2026-01-01T00:00:00Z") + stamped(0.5, "2026-01-03T00:00:00Z") + assistant(3000));
	ext.module.addForkChildren(scan, new Map(), [
		{ id: "r1", name: "warm", role: "reader", state: "running", files: join(dir, "f"), startedAt },
		{ id: "r2", name: "gone", role: "writer", state: "done", files: join(dir, "none"), startedAt },
	]);
	const { tree, nodes } = await ext.module.sampleChildren(scan, new Map());
	assert.deepEqual(nodes.map((n: any) => [n.label, n.definition, n.state, n.tokens]), [["warm", "reader", "live", 3000], ["gone", "writer", "finished", null]]);
	assert.deepEqual(tree, { tokens: 20 + 3000, cost: 0.5 });
});

test("a resumed fork keeps billing from its first start", async () => {
	const stamped = (cost: number, timestamp: string) => line({ ...JSON.parse(costed(cost)), timestamp });
	writeFileSync(join(dir, "f", "seed.jsonl"), stamped(5, "2026-01-01T00:00:00Z") + stamped(0.5, "2026-01-03T00:00:00Z") + stamped(0.25, "2026-01-05T00:00:00Z"));
	const [firstStartedAt, startedAt] = ["2026-01-02T00:00:00Z", "2026-01-04T00:00:00Z"].map(Date.parse);
	ext.module.addForkChildren(scan, new Map(), [{ id: "r1", name: "warm", role: "reader", state: "running", files: join(dir, "f"), startedAt, firstStartedAt }]);
	assert.equal((await ext.module.sampleChildren(scan, new Map())).tree.cost, 0.75);
});

test("fork children skip queued runs and add a live team's members, as the fork widget counts them", async () => {
	const team = join(dir, "team");
	writeFileSync(join(team, "members.json"), JSON.stringify([{ id: "m1", name: "member", role: "writer", state: "running", files: join(dir, "m"), startedAt: 0 }]));
	ext.module.addForkChildren(scan, new Map(), [
		{ id: "t1", name: "team", role: "team", state: "running", files: team, startedAt: 0 },
		{ id: "q1", name: "waiting", role: "reader", state: "running", queued: { message: "m", resume: false }, startedAt: 0 },
	]);
	assert.deepEqual([...scan.children.values()].map((child: any) => child.label), ["team", "member"]);
});

test("a team's members count as finished once the team is no longer live, and an ended team is read once", async () => {
	const team = join(dir, "team");
	writeFileSync(join(team, "members.json"), JSON.stringify([{ id: "m1", name: "member", role: "writer", state: "running", files: join(dir, "m"), startedAt: 0 }]));
	const run = { id: "t1", name: "team", role: "team", state: "running", files: team, startedAt: 0 };
	ext.module.addForkChildren(scan, new Map(), [run]);
	ext.module.addForkChildren(scan, new Map(), [{ ...run, state: "cancelled" }]);
	writeFileSync(join(team, "members.json"), JSON.stringify([{ id: "m2", name: "late", role: "writer", state: "running", startedAt: 0 }]));
	ext.module.addForkChildren(scan, new Map(), [{ ...run, state: "cancelled" }]);
	assert.deepEqual([...scan.children.values()].map((child: any) => [child.label, child.done]), [["team", true], ["member", true]]);
});

test("a finished run's session files are not listed again on later samples", async () => {
	writeFileSync(join(dir, "c", "session", "s.jsonl"), assistant(7000));
	const run = { id: "r1", name: "cold", role: "reader", state: "done", model: "prov/mod", files: join(dir, "c"), startedAt: 0 };
	ext.module.addForkChildren(scan, new Map(), [run]);
	const listed = vi.spyOn(fs, "statSync");
	listed.mockClear();
	ext.module.addForkChildren(scan, new Map(), [run]);
	assert.deepEqual(listed.mock.calls, []);
	ext.module.addForkChildren(scan, new Map(), [{ ...run, startedAt: 5 }]);
	assert.equal(listed.mock.calls.length > 0, true);
});

test("a live cold worker's tokens come from its session directory", async () => {
	writeFileSync(join(dir, "c", "session", "s.jsonl"), assistant(7000));
	const run = { id: "r1", name: "cold", role: "reader", state: "running", model: "prov/mod", files: join(dir, "c"), startedAt: 0 };
	const tokens = async () => {
		ext.module.addForkChildren(scan, scans, [run]);
		return (await ext.module.sampleChildren(scan, scans)).nodes[0].tokens;
	};
	const scans = new Map();
	assert.equal(await tokens(), 7000);
	appendFileSync(join(dir, "c", "session", "s.jsonl"), assistant(9000));
	assert.equal(await tokens(), 9000);
});

test("a resumed cold worker bills every session file it has had, live and after a reload", async () => {
	const [sessions, seed] = [join(dir, "c", "session"), join(dir, "c", "seed.jsonl")];
	writeFileSync(seed, costed(0.125));
	writeFileSync(join(sessions, "a.jsonl"), costed(0.5) + costed(0.25));
	const run = { id: "r1", name: "cold", role: "reader", state: "running", model: "prov/mod", files: join(dir, "c"), startedAt: 0 };
	const cost = async (scans: Map<string, unknown>) => (ext.module.addForkChildren(scan, scans, [run]), (await ext.module.sampleChildren(scan, scans)).tree.cost);
	const scans = new Map();
	assert.equal(await cost(scans), 0.875);
	writeFileSync(join(sessions, "b.jsonl"), costed(2));
	[[join(sessions, "a.jsonl"), 1], [join(sessions, "b.jsonl"), 2], [sessions, 2]].forEach(([file, at]) => memory.touch(file as string, at as number));
	assert.deepEqual([await cost(scans), await cost(new Map())], [2.875, 2.875]);
});

test("a finished cold worker's billed usage stays in the tree after its run files are removed, live and after a reload", async () => {
	writeFileSync(join(dir, "c", "session", "a.jsonl"), costed(0.5));
	const retained = join(dir, "agent", "sessions", "pi-context");
	writeFileSync(join(retained, "cold-r1.jsonl"), costed(0.5));
	writeFileSync(join(retained, "cold-r1-0a1b2c3d.jsonl"), costed(0.25));
	writeFileSync(join(retained, "cold-r10.jsonl"), costed(8));
	const run = { id: "r1", name: "cold", role: "reader", state: "running", model: "prov/mod", files: join(dir, "c"), startedAt: 0 };
	const scans = new Map();
	const cost = async (current: object) => (ext.module.addForkChildren(scan, scans, [current]), (await ext.module.sampleChildren(scan, scans)).tree.cost);
	assert.equal(await cost(run), 0.5);
	memory.remove(join(dir, "c"));
	assert.equal(await cost({ ...run, state: "done" }), 0.5);
	scan = ext.module.createScan("owner");
	scans.clear();
	assert.equal(await cost({ ...run, state: "done" }), 0.75);
});

test("after a reload, a swept team's members are found in its retained session and still billed", async () => {
	const retained = join(dir, "agent", "sessions", "pi-context");
	const saved = (data: object) => line({ type: "custom", customType: "pi-context-run", data });
	writeFileSync(join(retained, "team-t1.jsonl"), saved({ id: "m1", name: "member", role: "writer", state: "running", owner: "t1", files: join(dir, "m"), startedAt: 0 }) + saved({ id: "m1", delta: true, state: "done" }) + saved({ id: "x1", name: "other", role: "reader", state: "done", owner: "t9", startedAt: 0 }));
	writeFileSync(join(retained, "member-m1.jsonl"), costed(0.5));
	writeFileSync(join(retained, "other-x1.jsonl"), costed(8));
	const scans = new Map();
	ext.module.addForkChildren(scan, scans, [{ id: "t1", name: "team", role: "team", state: "done", files: join(dir, "team"), startedAt: 0 }]);
	assert.equal((await ext.module.sampleChildren(scan, scans)).tree.cost, 0.5);
});

test("a live team's retained session is read again only after it changed", () => {
	const file = join(dir, "agent", "sessions", "pi-context", "cachedteam-c1.jsonl");
	const saved = (id: string) => line({ type: "custom", customType: "pi-context-run", data: { id, name: "member", role: "writer", state: "running", owner: "c1", files: join(dir, id), startedAt: 0 } });
	const members = () => {
		const root = ext.module.createScan("owner");
		ext.module.addForkChildren(root, new Map(), [{ id: "c1", name: "cachedteam", role: "team", state: "running", files: join(dir, "team"), startedAt: 0 }]);
		return [...root.children.keys()].filter((id) => id !== "c1");
	};
	writeFileSync(file, saved("m1"));
	memory.touch(file, 1);
	assert.deepEqual(members(), ["m1"]);
	const reads = vi.spyOn(fs, "readFileSync");
	reads.mockClear();
	assert.deepEqual(members(), ["m1"]);
	assert.equal(reads.mock.calls.filter(([path]) => path === file).length, 0);
	writeFileSync(file, saved("m2"));
	memory.touch(file, 1);
	assert.deepEqual(members(), ["m2"]);
});

test("a retained team session no longer sampled is dropped from the cache and read again when sampled later", () => {
	const file = join(dir, "agent", "sessions", "pi-context", "prunedteam-c1.jsonl");
	const team = { id: "c1", name: "prunedteam", role: "team", state: "running", files: join(dir, "team"), startedAt: 0 };
	writeFileSync(file, line({ type: "custom", customType: "pi-context-run", data: { id: "m1", name: "member", role: "writer", state: "running", owner: "c1", files: join(dir, "m1"), startedAt: 0 } }));
	memory.touch(file, 1);
	const reads = vi.spyOn(fs, "readFileSync");
	const sample = (runs: object[]) => ext.module.addForkChildren(ext.module.createScan("owner"), new Map(), runs);
	const readCount = () => reads.mock.calls.filter(([path]) => path === file).length;
	sample([team]);
	reads.mockClear();
	sample([team]);
	assert.equal(readCount(), 0);
	sample([]);
	sample([team]);
	assert.equal(readCount(), 1);
});

test("a retained team session that failed to stat or read is read again on the next sample", () => {
	const file = join(dir, "agent", "sessions", "pi-context", "failteam-c1.jsonl");
	const members = () => {
		const root = ext.module.createScan("owner");
		ext.module.addForkChildren(root, new Map(), [{ id: "c1", name: "failteam", role: "team", state: "running", files: join(dir, "team"), startedAt: 0 }]);
		return [...root.children.keys()].filter((id) => id !== "c1");
	};
	writeFileSync(file, line({ type: "custom", customType: "pi-context-run", data: { id: "m1", name: "member", role: "writer", state: "running", owner: "c1", files: join(dir, "m1"), startedAt: 0 } }));
	const denied = () => Object.assign(new Error("EACCES"), { code: "EACCES" });
	vi.spyOn(fs, "statSync").mockImplementationOnce(() => { throw denied(); });
	assert.deepEqual(members(), []);
	vi.spyOn(fs, "readFileSync").mockImplementationOnce(() => { throw denied(); });
	assert.deepEqual(members(), []);
	assert.deepEqual(members(), ["m1"]);
});

test("an unreadable retained team session is skipped and the team's other sessions are still read", async () => {
	const retained = join(dir, "agent", "sessions", "pi-context");
	memory.mkdir(join(retained, "team-t1.jsonl"));
	writeFileSync(join(retained, "team-t1-0123abcd.jsonl"), line({ type: "custom", customType: "pi-context-run", data: { id: "m1", name: "member", role: "writer", state: "done", owner: "t1", files: join(dir, "m"), startedAt: 0 } }));
	writeFileSync(join(retained, "member-m1.jsonl"), costed(0.5));
	const scans = new Map();
	ext.module.addForkChildren(scan, scans, [{ id: "t1", name: "team", role: "team", state: "done", files: join(dir, "team"), startedAt: 0 }]);
	assert.equal((await ext.module.sampleChildren(scan, scans)).tree.cost, 0.5);
});

test("the report counts only live sessions and the footer shows the billed tree total and its rate", () => {
	const sample = {
		nodes: [node("a", "live", 2000, 10000, 20), node("b", "live", null, null, null), node("c", "finished", 400, 1000, 40)],
		partial: false,
		session: { tokens: 5000, cost: 1.2 },
		tree: { tokens: 9_000_000, cost: 8.4 },
	};
	const bare = { nodes: [], partial: true, session: { tokens: 0, cost: 0 }, tree: { tokens: 0, cost: 0 } };
	assert.equal(
		ext.module.formatReport({ tokens: 1000, contextWindow: 10000, percent: 10 }, sample),
		[
			"Live context: 3k+ across 3 sessions",
			"Running",
			"  lead  1k / 10k (10%)",
			"  a (worker)  2k / 10k (20%)",
			"  b (worker)  unknown",
			"Finished (last known)",
			"  c (worker)  400 / 1k (40%)",
			"Tree cumulative: 9.0M tokens, $8.40",
		].join("\n"),
	);
	assert.equal(ext.module.formatContext(sample), "\u03a39.0M");
	assert.equal(ext.module.formatContext(bare), "\u03a30 partial");
	assert.equal(ext.module.formatContext({ ...bare, partial: false, tree: { tokens: 4_626_900_000, cost: 0 } }), "\u03a34.6B");
	assert.equal(ext.module.formatCost({ ...bare, session: { tokens: 0, cost: 585.57 }, tree: { tokens: 0, cost: 765.04 } }), "$586/$765");
});

describe("publishing the footer", () => {
	const keys = ["llm-prompts/context-total:ctx", "llm-prompts/context-total:cost"];
	const sample = { nodes: [], partial: false, session: { tokens: 0, cost: 1.2 }, tree: { tokens: 109_600_000, cost: 8.4 }, cache: { total: 38, latest: 25 } };
	const publish = (active: string[]) => {
		const statuses: unknown[][] = [];
		const events = makeEvents();
		events.on("zentui:variable-capability", (payload) => {
			if (active.includes(payload.key)) payload.active = true;
		});
		ext.module.publishFooter({ events }, { setStatus: (...args: unknown[]) => statuses.push(args) }, sample);
		return { published: events.emitted.filter(([event]) => event === "zentui:variable").map(([, { key, text }]: any) => [key, text]), statuses };
	};

	test("active variables publish the total and the cost, without rates, and clear the status line", () => {
		const { published, statuses } = publish(keys);
		assert.deepEqual(published, [[keys[0], "\u03a3109.6M"], [keys[1], "$1.20/$8.40"]]);
		assert.deepEqual(statuses, [["context-total", undefined]]);
	});

	test("inactive variables fall back to one status line with the total and the cost", () => {
		assert.deepEqual(publish([]), { published: [], statuses: [["context-total", "\u03a3109.6M $1.20/$8.40"]] });
	});
});

test("the footer shows no rates or cache hit rates", async () => {
	memory.write(join(dir, "agent/context-total.json"), '{"footer":true}');
	const reply = (input: number, cacheRead: number, cacheWrite: number) => ({
		type: "message",
		message: { role: "assistant", stopReason: "stop", usage: { input, output: 0, cacheRead, cacheWrite, totalTokens: input + cacheRead + cacheWrite, cost: { total: 0 } } },
	});
	const entries = [reply(100, 0, 900), { type: "message", message: { role: "user" } }, reply(100, 900, 0), reply(250, 250, 500)];
	const ctx = ext.makeCtx({
		mode: "tui",
		sessionManager: { getSessionId: () => "lead", getEntries: () => entries } as any,
		modelRegistry: { find: () => undefined } as any,
		getContextUsage: () => undefined,
	});
	await ext.fire("session_start", {}, ctx);
	await new Promise((resolve) => setTimeout(resolve, 300));
	await ext.fire("session_shutdown", {}, ctx);
	assert.deepEqual(
		ctx.statuses.filter(([, text]: any) => text),
		[["context-total", "\u03a33k $0.00/$0.00"]],
	);
});

test("the lead tracker reads only new entries and restarts on a new session or a shorter list", () => {
	const tracker = ext.module.createLeadTracker();
	const entry = (cost: number) => JSON.parse(costed(cost));
	const cost = (sessionId: string, entries: object[]) => ext.module.scanUsage(ext.module.syncLead(tracker, sessionId, entries)).cost;
	const first = entry(1);
	assert.equal(cost("lead", [first]), 1);
	assert.equal(cost("lead", [first, entry(2)]), 3);
	assert.equal(cost("other", [entry(4)]), 4);
	assert.equal(cost("other", []), 0);
});

test("config clamps the interval and rewrites the footer keeping other keys", () => {
	const file = join(dir, "context-total.json");
	writeFileSync(file, '{"footer":false,"intervalSeconds":1,"x":1}');
	assert.deepEqual(ext.module.readConfig(file), { footer: false, intervalSeconds: 2 });
	ext.module.writeFooterSetting(file, true);
	assert.deepEqual(ext.module.readConfig(file), { footer: true, intervalSeconds: 2 });
	assert.deepEqual(JSON.parse(memory.read(file)), { footer: true, intervalSeconds: 1, x: 1 });
});

describe("pace event", () => {
	test("is emitted in the terminal UI with the footer off", async () => {
		memory.write(join(dir, "agent/context-total.json"), '{"footer":false}');
		const ctx = ext.makeCtx({
			mode: "tui",
			sessionManager: { getSessionId: () => "lead", getEntries: () => [] } as any,
			modelRegistry: { find: () => undefined } as any,
			getContextUsage: () => ({ tokens: 5000, contextWindow: 200_000, percent: 2.5 }),
		});
		await ext.fire("session_start", {}, ctx);
		await new Promise((resolve) => setTimeout(resolve, 300));
		await ext.fire("session_shutdown", {}, ctx);
		const paces = ext.pi.emitted.filter(([event]) => event === "llm-prompts:pace");
		assert.equal(paces.length, 1);
		assert.deepEqual({ ...(paces[0][1] as object), at: 0 }, { at: 0, sigmaPerMin: 0, contextTokens: 5000, contextPerMin: 0, contextWindow: 200_000 });
		assert.deepEqual(ctx.statuses.filter(([, text]: any) => text), []);
	});
});

describe("pace event after a context drop", () => {
	test("regrowth after a compaction is measured from the new level", async (t) => {
		memory.write(join(dir, "agent/context-total.json"), '{"footer":false,"intervalSeconds":2}');
		vi.useFakeTimers({ toFake: ["setInterval", "clearInterval", "Date"], now: 0 });
		t.onTestFinished(() => void vi.useRealTimers());
		ext = await loadExtension("context-total", { agentDir: join(dir, "agent") });
		let tokens = 100_000;
		const ctx = ext.makeCtx({
			mode: "tui",
			sessionManager: { getSessionId: () => "lead", getEntries: () => [] } as any,
			modelRegistry: { find: () => undefined } as any,
			getContextUsage: () => ({ tokens, contextWindow: 200_000, percent: 0 }),
		});
		const advance = async (ms: number) => {
			vi.advanceTimersByTime(ms);
			await new Promise((resolve) => setImmediate(resolve));
		};
		await ext.fire("session_start", {}, ctx);
		await advance(100);
		tokens = 10_000;
		await ext.fire("session_compact", {}, ctx);
		await advance(2300);
		tokens = 20_000;
		await advance(2000);
		await ext.fire("session_shutdown", {}, ctx);
		const last = ext.pi.emitted.filter(([event]) => event === "llm-prompts:pace").at(-1)?.[1] as { contextTokens: number; contextPerMin: number };
		assert.equal(last.contextTokens, 20_000);
		assert.ok(last.contextPerMin > 0);
	});

	test("the command samples only after the timer's sample finished", async () => {
		const pacesAtStart: number[] = [];
		const ctx = ext.makeCtx({
			mode: "tui",
			sessionManager: {
				getSessionId: () => (pacesAtStart.push(ext.pi.emitted.filter(([event]) => event === "llm-prompts:pace").length), "lead"),
				getEntries: () => [],
			} as any,
			modelRegistry: { find: () => undefined } as any,
			getContextUsage: () => undefined,
		});
		await Promise.all([ext.fire("session_start", {}, ctx), ext.runCommand("context-total", "", ctx)]);
		await ext.fire("session_shutdown", {}, ctx);
		assert.deepEqual(pacesAtStart, [0, 0, 1]);
	});
});

describe("headless modes", () => {
	const SETTLE_MS = 300;

	async function runSession(mode: string) {
		memory.write(join(dir, "agent/context-total.json"), '{"footer":true}');
		const ctx = ext.makeCtx({
			mode,
			sessionManager: { getSessionId: () => "lead", getEntries: () => [] } as any,
			modelRegistry: { find: () => undefined } as any,
			getContextUsage: () => undefined,
		});
		await ext.fire("session_start", {}, ctx);
		await new Promise((resolve) => setTimeout(resolve, SETTLE_MS));
		await ext.runCommand("context-total", "", ctx);
		await ext.fire("session_shutdown", {}, ctx);
		return { emitted: ext.pi.emitted, status: ctx.statuses, notices: ctx.notices };
	}

	test("footer, report and cleanup do nothing without the terminal UI", async () => {
		for (const mode of ["rpc", "json", "print"]) {
			const { emitted, status, notices } = await runSession(mode);
			assert.deepEqual(emitted.filter(([event]) => event === "zentui:variable"), []);
			assert.deepEqual(status, []);
			assert.deepEqual(notices, []);
		}
	});

});

describe("reload", () => {
	const REGISTRY = Symbol.for("pi-context.registry");
	afterAll(() => {
		delete (globalThis as any)[REGISTRY];
		delete (globalThis as any)[Symbol.for("llm-prompts.context-total-scans")];
	});

	test("a reload into a new extension instance of the same session does not read a finished fork's file again", async () => {
		delete (globalThis as any)[Symbol.for("llm-prompts.context-total-scans")];
		ext = await loadExtension("context-total", { agentDir: join(dir, "agent") });
		const files = join(dir, "run1");
		writeFileSync(join(files, "seed.jsonl"), assistant(1000));
		(globalThis as any)[REGISTRY] = { withArchived: () => [{ id: "r1", name: "f", role: "worker", state: "done", files, startedAt: 1 }] };
		const opened: string[] = [];
		const open = (vi.isMockFunction(fs.promises.open) ? (fs.promises.open as any).getMockImplementation() : undefined) ?? fs.promises.open;
		const spy = vi.spyOn(fs.promises, "open").mockImplementation(((file: string, ...rest: unknown[]) => (opened.push(String(file)), (open as any)(file, ...rest))) as any);
		const ctx = ext.makeCtx({
			mode: "tui",
			sessionManager: { getSessionId: () => "lead", getEntries: () => [] } as any,
			modelRegistry: { find: () => undefined } as any,
			getContextUsage: () => undefined,
		});
		try {
			await ext.fire("session_start", {}, ctx);
			await new Promise((resolve) => setTimeout(resolve, 100));
			await ext.fire("session_shutdown", {}, ctx);
			ext = await loadExtension("context-total", { agentDir: join(dir, "agent") });
			await ext.fire("session_start", { reason: "reload" }, ctx);
			await new Promise((resolve) => setTimeout(resolve, 100));
			await ext.fire("session_shutdown", {}, ctx);
		} finally { spy.mockRestore(); }
		assert.equal(opened.filter((file) => file.endsWith("seed.jsonl")).length, 1);
	});
});
