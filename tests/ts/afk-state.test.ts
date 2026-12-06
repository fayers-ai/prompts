import assert from "node:assert/strict";
import { test } from "node:test";
import fs from "node:fs";
import path from "node:path";
import { tempDir } from "./helpers.ts";
import { afkActive, registerAfkState, writeAfkState } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/afk-state.ts";
import { afkOn } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/background.ts";
import { maxLive, maxWork } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/fork.ts";

const setup = (limits = '{"maxLive":4,"maxWork":3,"afkFactor":2}') => {
	const dir = tempDir("afk");
	fs.mkdirSync(path.join(dir, "pi-context", "afk"), { recursive: true });
	fs.writeFileSync(path.join(dir, "pi-context", "forks.json"), limits);
	return { dir, file: (name: string) => path.join(dir, "pi-context", "afk", name) };
};

test("a session's AFK state file raises the fork limit by afkFactor, not the work limit, until it is cleared", () => {
	const { dir } = setup();
	assert.equal(maxLive(dir), 4);
	writeAfkState(dir, "s1", true);
	assert.equal(afkActive(dir), true);
	assert.equal(maxLive(dir), 8);
	assert.equal(maxWork(dir), 3);
	writeAfkState(dir, "s1", false);
	assert.equal(maxLive(dir), 4);
});

test("afkFactor below 1 lowers the fork limit, to at least 1", () => {
	const { dir } = setup('{"maxLive":5,"afkFactor":0.5}');
	writeAfkState(dir, "s1", true);
	assert.equal(maxLive(dir), 2);
	fs.writeFileSync(path.join(dir, "pi-context", "forks.json"), '{"maxLive":1,"afkFactor":0.1}');
	assert.equal(maxLive(dir), 1);
});

test("without afkFactor in forks.json the fork limit stays", () => {
	const { dir } = setup('{"maxLive":4}');
	writeAfkState(dir, "s1", true);
	assert.equal(maxLive(dir), 4);
});

test("a pid whose start time differs is not AFK", { skip: !fs.existsSync("/proc/self/stat") }, () => {
	const { dir, file } = setup();
	writeAfkState(dir, "s", true);
	const [pid, start] = fs.readFileSync(file("s.pid"), "utf8").split(" ");
	fs.writeFileSync(file("s.pid"), `${pid} ${Number(start) + 1}`);
	assert.equal(afkActive(dir), false);
});

const fakePi = (active: string[], branch: unknown[] = []) => {
	const handlers = new Map<string, (event: unknown, ctx: unknown) => void>();
	const commands = new Map<string, (args: string, ctx: unknown) => void>();
	const state = { active, branch, status: undefined as string | undefined, sent: [] as unknown[] };
	const pi = {
		on: (name: string, handler: any) => handlers.set(name, handler),
		registerCommand: (name: string, options: any) => commands.set(name, options.handler),
		registerShortcut: (key: string, options: any) => commands.set(key, (_args, ctx) => options.handler(ctx)),
		sendMessage: (message: unknown) => state.sent.push(message),
		getActiveTools: () => state.active,
		setActiveTools: (tools: string[]) => (state.active = tools),
		appendEntry: (customType: string, data: unknown) => state.branch.push({ type: "custom", customType, data }),
	};
	const ctx = { sessionManager: { getSessionId: () => "s1", getBranch: () => state.branch }, hasPendingMessages: () => queued, ui: { setStatus: (_key: string, text?: string) => (state.status = text) } };
	let queued = false;
	return { pi, state, fire: (name: string, event = {}) => handlers.get(name)!(event, ctx), run: (name: string, args = "") => commands.get(name)!(args, ctx), queue: (on: boolean) => (queued = on) };
};

test("registerAfkState writes the file at turn end, keeps the answer, and removes the file at shutdown", () => {
	const { dir, file } = setup();
	const { pi, fire } = fakePi([]);
	let on = false;
	const afk = registerAfkState(pi as any, dir, () => on);
	fire("session_start");
	assert.equal(afk(), false);
	assert.equal(fs.existsSync(file("s1.pid")), false);
	on = true;
	fire("turn_end");
	assert.equal(afk(), true);
	assert.equal(fs.existsSync(file("s1.pid")), true);
	on = false;
	fire("turn_end");
	assert.equal(fs.existsSync(file("s1.pid")), false);
	on = true;
	fire("turn_end");
	fire("session_shutdown");
	assert.equal(afk(), false);
	assert.equal(fs.existsSync(file("s1.pid")), false);
});

test("an AFK session is not offered ask_user, and gets it back when the user is back", () => {
	const { dir } = setup();
	const { pi, state, fire } = fakePi(["read", "ask_user", "asks"]);
	let on = true;
	registerAfkState(pi as any, dir, () => on);
	fire("session_start");
	assert.deepEqual(state.active, ["read", "asks"]);
	on = false;
	fire("turn_end");
	assert.deepEqual(state.active, ["read", "asks", "ask_user"]);
});

test("a resumed AFK session gets ask_user back when the user is back", () => {
	const { dir } = setup();
	const first = fakePi(["read", "ask_user"]);
	let on = true;
	registerAfkState(first.pi as any, dir, () => on);
	first.fire("session_start");
	const resumed = fakePi(first.state.active, first.state.branch);
	registerAfkState(resumed.pi as any, dir, () => on);
	resumed.fire("session_start");
	on = false;
	resumed.fire("turn_end");
	assert.deepEqual(resumed.state.active, ["read", "ask_user"]);
});

test("the first request after the user goes AFK or comes back has the matching tools", () => {
	const { dir } = setup();
	const { pi, state, fire } = fakePi(["read", "ask_user"]);
	registerAfkState(pi as any, dir, (_ctx, prompts) => prompts.includes("afk"));
	fire("session_start");
	fire("before_agent_start", { messageType: "user", prompt: "afk" });
	assert.deepEqual(state.active, ["read"]);
	fire("before_agent_start", { messageType: "user", prompt: "back" });
	assert.deepEqual(state.active, ["read", "ask_user"]);
});

test("a message queued during a run sets the tools of the turn that delivers it", () => {
	const { dir } = setup();
	const { pi, state, fire, queue } = fakePi(["read", "ask_user"]);
	registerAfkState(pi as any, dir, (_ctx, prompts) => prompts.includes("afk"));
	fire("session_start");
	fire("input", { text: "afk", streamingBehavior: "steer" });
	assert.deepEqual(state.active, ["read"]);
	queue(true);
	fire("turn_end");
	assert.deepEqual(state.active, ["read"]);
	queue(false);
	fire("turn_end");
	assert.deepEqual(state.active, ["read", "ask_user"]);
});

test("/afk and the AFK key switch AFK on with the footer showing it and ask_user hidden, a reply keeps it on, and /back ends it", () => {
	const { dir } = setup();
	const { pi, state, fire, run } = fakePi(["read", "ask_user"]);
	const prompt = (text: string) => state.branch.push({ type: "message", message: { role: "user", content: text } });
	registerAfkState(pi as any, dir, (ctx: any) => afkOn(ctx.sessionManager.getBranch()));
	fire("session_start");
	run("afk", "back at 6");
	assert.deepEqual([state.active, state.status], [["read"], "AFK"]);
	prompt("I'm back for a sec, keep going");
	fire("turn_end");
	assert.deepEqual(state.active, ["read"]);
	run("back");
	assert.deepEqual([state.active, state.status], [["read", "ask_user"], undefined]);
	run("ctrl+shift+y");
	assert.equal(state.status, "AFK");
	assert.equal(state.sent.length, 3);
});
