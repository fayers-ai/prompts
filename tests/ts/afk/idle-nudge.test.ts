import "../helpers.ts";
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { test } from "vitest";
import { Background, registerBackgroundHooks } from "../../../src/llm_prompts/prompts/pi/extensions/pi-context/background.ts";
import { savedRunsIn } from "../../../src/llm_prompts/prompts/pi/extensions/pi-context/run-saves.ts";
import { processStart, psStart, Registry, type Run } from "../../../src/llm_prompts/prompts/pi/extensions/pi-context/registry.ts";

delete process.env.PI_CONTEXT_RUN_ID;

const run = (id: string): Run => ({ id, name: id, role: "reader", state: "running", task: "t", startedAt: 1 });

const STAFF = "MUST staff 2 free writer slots while AFK: look for open work no fork owns, earliest target day first: planned or in-progress memory `task/` entities, open issues of your repos that no fork or ask owns, by priority, then oldest first (repos from `work.own_repos` or the workspace), open tickets, your open non-draft PRs that no fork or ask owns and that are not in the merge queue, and other planned work and start a fork on each, or name a reason per open issue: blocked on another open issue, needs a secret or user login, or hard to undo. A user focus is a priority order, so start the rest after it. One blanket reason does not count.";

const parent = { pid: process.ppid, pidStart: processStart(process.ppid) };

const session = (afk: () => boolean) => {
	const handlers: Record<string, (event: any, ctx: any) => any> = {};
	const pi = { on: (event: string, handler: any) => (handlers[event] = handler), sendMessage: () => {}, appendEntry: () => {} };
	const registry = new Registry();
	const background = new Background(pi as any, registry);
	registerBackgroundHooks(pi as any, background, registry);
	background.capacity = { limit: () => 2, afk };
	const settle = (hasUI = true) => handlers.agent_before_settle({ entries: [], continue: false }, { isIdle: () => true, hasUI });
	return { handlers, registry, background, settle };
};

test("while AFK is on with no fork live and a writer slot free, main's settle carries one nudge to staff open work until a fork runs or finishes, even after the user writes", async () => {
	let afk = true;
	const { handlers, registry, background, settle } = session(() => afk);
	const userWrites = () => handlers.before_agent_start({ messageType: "user", prompt: "hi" }, {});
	registry.start({ ...run("a"), role: "writer" });
	background.capacity!.limit = () => 1;
	assert.equal(await settle(), undefined);
	background.capacity!.limit = () => 2;
	background.cancel("a");
	const nudge = { entries: [{ type: "custom_message", customType: "pi-context-results", content: `0 forks running while AFK. [slots: 2 writer, 2 reader free]\n${STAFF}`, display: false }], continue: true };
	assert.deepEqual(await settle(), nudge);
	assert.equal(await settle(), undefined);
	background.capacity!.limit = () => 0;
	assert.equal(await settle(), undefined);
	background.capacity!.limit = () => 2;
	assert.equal(await settle(), undefined);
	userWrites();
	assert.equal(await settle(), undefined);
	registry.start({ ...run("b"), role: "writer" });
	background.track("b");
	background.capacity!.limit = () => 1;
	assert.equal(await settle(), undefined);
	background.capacity!.limit = () => 2;
	background.cancel("b");
	assert.equal(await settle(), undefined);
	registry.start(run("c"));
	background.track("c");
	background.finish({ isIdle: () => true } as any, "c", { state: "done", outcome: "done", ref: "rc" }, "OUTCOME done ref:rc");
	handlers.agent_settled({ aborted: false }, {});
	assert.deepEqual(await settle(), nudge);
	userWrites();
	afk = false;
	assert.equal(await settle(), undefined);
});

test("while AFK is on, a digest that would reach an idle main quietly continues the settle, and the nudge follows on the next one", async () => {
	const { registry, background, settle } = session(() => true);
	registry.start({ ...run("a"), work: "fix" });
	void background.hold();
	background.finish({ isIdle: () => true } as any, "a", { state: "done", outcome: "done", ref: "rc" }, "OUTCOME done ref:https://github.com/o/r/pull/7");
	const settled = await settle();
	assert.deepEqual([settled.continue, settled.entries[0].content], [true, `[fork a done] ref rc\n0 forks still running. [slots: 2 writer, 2 reader free]\n${STAFF}`]);
	assert.match((await settle()).entries[0].content, /^0 forks running while AFK\./);
});

test("while AFK with forks live, a writer slot free and work below the cap, the settle repeats the staff line only when the free writer slots or queued asks change, not for work counts or reader forks", async () => {
	let [work, full] = ["[work: 3/10]", false];
	const { registry, background, settle } = session(() => true);
	Object.assign(background.capacity!, { workNote: () => work, workFull: () => full });
	registry.start(run("a"));
	const staffed = (count: string, note: string) => ({ entries: [{ type: "custom_message", customType: "pi-context-results", content: `${count} running while AFK. [slots: 2 writer, 1 reader free] ${note}\n${STAFF}`, display: false }], continue: true });
	assert.deepEqual(await settle(), staffed("1 fork", work));
	assert.equal(await settle(), undefined);
	work = "[work: 2/10]";
	assert.equal(await settle(), undefined);
	registry.start(run("r"));
	assert.equal(await settle(), undefined);
	work = "[work: 10/10]";
	full = true;
	assert.equal(await settle(), undefined);
});

test("the idle nudge stays quiet while a lost run still runs in another live pi process", async () => {
	const { registry, settle } = session(() => true);
	registry.start(run("a"));
	registry.update("a", { state: "lost", ...parent });
	assert.equal(await settle(), undefined);
	registry.update("a", { pid: process.pid, pidStart: processStart(process.pid) });
	assert.equal((await settle())?.continue, true);
});

test("the idle nudge fires once the other pi process saved the lost run as ended, or its pid now belongs to a newer process", async () => {
	const { registry, background, settle } = session(() => true);
	const file = path.join(fs.mkdtempSync(path.join(os.tmpdir(), "idle-nudge-")), "session.jsonl");
	const saved = (data: object) => fs.appendFileSync(file, `${JSON.stringify({ type: "custom", customType: "pi-context-run", data })}\n`);
	background.sessionFile = file;
	registry.start(run("a"));
	registry.update("a", { state: "lost", ...parent });
	saved({ ...run("a"), ...parent });
	assert.equal(await settle(), undefined);
	saved({ id: "a", delta: true, state: "done" });
	assert.equal((await settle())?.continue, true);
	const other = session(() => true);
	other.registry.start(run("b"));
	other.registry.update("b", { state: "lost", pid: process.ppid, pidStart: parent.pidStart! + 1 });
	assert.equal((await other.settle())?.continue, true);
});

test("without /proc a process start time comes from ps, and a dead pid has none", () => {
	const before = Date.now();
	const child = spawn("sleep", ["30"]);
	const after = Date.now();
	try {
		// ps floors its start time to the second, from a boot time it also floors to the second.
		const start = psStart(child.pid!)!;
		assert.ok(start > before - 2000 && start <= after, `${before} <= ${start} <= ${after}`);
	} finally {
		child.kill();
	}
	assert.equal(psStart(2 ** 22 + 1), undefined);
});

test("a session file that cannot be read holds no saved runs", () => {
	assert.equal(savedRunsIn(fs.mkdtempSync(path.join(os.tmpdir(), "idle-nudge-"))).size, 0);
});

test("the idle nudge stays quiet while another pi process saved a fork it started after this session began", async () => {
	const { background, settle } = session(() => true);
	const file = path.join(fs.mkdtempSync(path.join(os.tmpdir(), "idle-nudge-")), "session.jsonl");
	const saved = (data: object) => fs.appendFileSync(file, `${JSON.stringify({ type: "custom", customType: "pi-context-run", data })}\n`);
	background.sessionFile = file;
	saved({ ...run("later"), ...parent });
	assert.equal(await settle(), undefined);
	saved({ id: "later", delta: true, state: "done" });
	assert.equal((await settle())?.continue, true);
});

test("in a session with no UI, AFK adds no idle nudge and no staffing nudge to the digest, so the final answer stays the answer", async () => {
	const { handlers, registry, background, settle } = session(() => true);
	handlers.session_start({ reason: "startup" }, { hasUI: false, sessionManager: { getEntries: () => [] } });
	assert.equal(await settle(false), undefined);
	registry.start(run("a"));
	const held = background.hold();
	background.finish({ isIdle: () => true } as any, "a", { state: "done", outcome: "done", ref: "rc" }, "OUTCOME done ref:rc");
	await held;
	assert.equal((await settle(false)).entries[0].content, "[fork a done] ref rc\n0 forks still running. [slots: 2 writer, 2 reader free]");
	assert.equal(await settle(false), undefined);
});

test("after a reload, the staff nudge the session already holds is not sent again", async () => {
	const { handlers, settle } = session(() => true);
	const content = `0 forks running while AFK. [slots: 2 writer, 2 reader free]\n${STAFF}`;
	const sessionManager = { getEntries: () => [{ type: "custom_message", customType: "pi-context-results", content, display: false }], getBranch: () => [{ type: "custom_message", customType: "pi-context-results", content, display: false }], getSessionFile: () => undefined };
	handlers.session_start({ reason: "reload" }, { sessionManager, hasUI: true });
	assert.equal(await settle(), undefined);
});
