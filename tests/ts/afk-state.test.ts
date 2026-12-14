import assert from "node:assert/strict";
import { test } from "node:test";
import fs from "node:fs";
import path from "node:path";
import { SessionManager } from "@earendil-works/pi-coding-agent";
import { tempDir } from "./helpers.ts";
import { afkActive, registerAfkState, writeAfkState } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/afk-state.ts";
import { registerAutoApprove } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/permission/auto-approve.ts";
import { afkOn } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/background.ts";
import { maxLive, maxWork, worktreesRoot } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/fork.ts";

const setup = (limits = '{"maxLive":4,"maxWork":3,"afkFactor":2,"afkMaxWork":5}') => {
	const dir = tempDir("afk");
	process.env.PI_CONTEXT_STATE_DIR = path.join(dir, "pi-context");
	fs.mkdirSync(path.join(dir, "pi-context", "afk"), { recursive: true });
	fs.writeFileSync(path.join(dir, "pi-context", "forks.json"), limits);
	return { dir, file: (name: string) => path.join(dir, "pi-context", "afk", name) };
};

test("a session's AFK state file raises the fork limit by afkFactor and sets the work limit to afkMaxWork, until it is cleared", () => {
	const { dir } = setup();
	assert.equal(maxLive(dir), 4);
	writeAfkState(dir, "s1", true);
	assert.equal(afkActive(dir), true);
	assert.equal(maxLive(dir), 8);
	assert.equal(maxWork(dir, undefined, "s1"), 5);
	writeAfkState(dir, "s1", false);
	assert.equal(maxLive(dir), 4);
	assert.equal(maxWork(dir, undefined, "s1"), 3);
});

test("another session being AFK leaves the work limit of this session", () => {
	const { dir } = setup();
	writeAfkState(dir, "other", true);
	assert.equal(maxWork(dir, undefined, "s1"), 3);
	assert.equal(maxWork(dir, undefined, "other"), 5);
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

const fakePi = (active: string[], branch: unknown[] = [], hasUI = true, manager?: SessionManager) => {
	const handlers = new Map<string, (event: unknown, ctx: unknown) => unknown>();
	const commands = new Map<string, (args: string, ctx: unknown) => void>();
	const state = { active, branch, status: undefined as string | undefined, sent: [] as unknown[], renderers: {} as Record<string, any>, setTools: 0, idleWaits: 0 };
	const pi = {
		on: (name: string, handler: any) => handlers.set(name, handler),
		registerCommand: (name: string, options: any) => commands.set(name, options.handler),
		registerShortcut: (key: string, options: any) => commands.set(key, (_args, ctx) => options.handler(ctx)),
		sendMessage: (message: unknown) => state.sent.push(message),
		registerMessageRenderer: (type: string, renderer: any) => (state.renderers[type] = renderer),
		getActiveTools: () => state.active,
		setActiveTools: (tools: string[]) => ((state.setTools += 1), (state.active = tools)),
		appendEntry: (customType: string, data: unknown) => (manager ? manager.appendCustomEntry(customType, data) : state.branch.push({ type: "custom", customType, data })),
	};
	const ctx = { hasUI, waitForIdle: async () => void (state.idleWaits += 1), sessionManager: manager ?? { getSessionId: () => "s1", getBranch: () => state.branch }, hasPendingMessages: () => queued, ui: { setStatus: (_key: string, text?: string) => (state.status = text) } };
	let queued = false;
	return { pi, state, fire: (name: string, event = {}): unknown => handlers.get(name)!(event, ctx), run: (name: string, args = "") => commands.get(name)!(args, ctx), queue: (on: boolean) => (queued = on) };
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

test("a reload keeps the AFK state file and answer, and a quit removes them", () => {
	const { dir, file } = setup();
	const { pi, fire } = fakePi([]);
	registerAfkState(pi as any, dir, () => true);
	fire("turn_end");
	fire("session_shutdown", { reason: "reload" });
	assert.equal(afkActive(dir), true);
	assert.equal(fs.existsSync(file("s1.pid")), true);
	const reloaded = fakePi([]);
	const afkAfterReload = registerAfkState(reloaded.pi as any, dir, () => true);
	reloaded.fire("session_start", { reason: "reload" });
	assert.equal(afkAfterReload(), true);
	assert.equal(afkActive(dir), true);
	assert.equal(fs.existsSync(file("s1.pid")), true);
	reloaded.fire("session_shutdown", { reason: "quit" });
	assert.equal(afkAfterReload(), false);
	assert.equal(fs.existsSync(file("s1.pid")), false);
});

const askUser = { toolName: "ask_user" };

test("going AFK and coming back leave the tool list unchanged, and ask_user calls are blocked only while AFK", () => {
	const { dir } = setup();
	const { pi, state, fire } = fakePi(["read", "ask_user", "asks"]);
	let on = true;
	registerAfkState(pi as any, dir, () => on);
	fire("session_start");
	assert.deepEqual(state.active, ["read", "ask_user", "asks"]);
	assert.equal((fire("tool_call", askUser) as any)?.block, true);
	assert.equal(fire("tool_call", { toolName: "read" }), undefined);
	on = false;
	fire("turn_end");
	assert.deepEqual(state.active, ["read", "ask_user", "asks"]);
	assert.equal(fire("tool_call", askUser), undefined);
});

test("a message queued during a run switches AFK when the turn that delivers it starts", () => {
	const { dir } = setup();
	const { pi, state, fire, queue } = fakePi(["read", "ask_user"]);
	registerAfkState(pi as any, dir, (_ctx, prompts) => prompts.includes("afk"));
	fire("session_start");
	fire("input", { text: "afk", streamingBehavior: "steer" });
	queue(true);
	fire("turn_end");
	assert.equal((fire("tool_call", askUser) as any)?.block, true);
	queue(false);
	fire("turn_end");
	assert.equal(fire("tool_call", askUser), undefined);
	assert.deepEqual(state.active, ["read", "ask_user"]);
});

test("/afk and the AFK key switch AFK on with the footer showing it, a reply keeps it on, /back ends it, and the system prompt and tools never change", () => {
	const { dir } = setup();
	const { pi, state, fire, run } = fakePi(["read", "ask_user"]);
	const prompt = (text: string) => state.branch.push({ type: "message", message: { role: "user", content: text } });
	registerAfkState(pi as any, dir, (ctx: any) => afkOn(ctx.sessionManager.getBranch()));
	fire("session_start");
	run("afk", "back at 6");
	assert.deepEqual([state.active, state.status], [["read", "ask_user"], "AFK"]);
	prompt("I'm back for a sec, keep going");
	fire("turn_end");
	assert.equal((fire("tool_call", askUser) as any)?.block, true);
	run("back");
	assert.deepEqual([state.active, state.status], [["read", "ask_user"], undefined]);
	assert.equal(fire("tool_call", askUser), undefined);
	assert.equal(fire("before_agent_start", { messageType: "custom", systemPrompt: "SP" }), undefined);
	run("ctrl+shift+y");
	assert.equal(state.status, "AFK");
	assert.equal(state.sent.length, 3);
	assert.equal(state.setTools, 0);
});

test("resuming a session saved with an afk-hidden marker restores ask_user once", () => {
	const { dir } = setup();
	const branch = [{ type: "custom", customType: "afk-hidden", data: { hidden: ["ask_user"] } }];
	const first = fakePi(["read"], branch);
	registerAfkState(first.pi as any, dir, () => false);
	first.fire("session_start");
	assert.deepEqual(first.state.active, ["read", "ask_user"]);
	const again = fakePi(first.state.active, first.state.branch);
	registerAfkState(again.pi as any, dir, () => false);
	again.fire("session_start");
	assert.equal(again.state.setTools, 0);
});
test("auto-approve turns on at /afk and the AFK key, off at /back even with an afk skill prompt queued, and on again at a start or tree move only on an AFK branch", () => {
	const { dir } = setup();
	const start = (branch: unknown[]) => {
		const host = { ...fakePi([], branch), sent: [] as string[] };
		Object.assign(host.pi, { getCommands: () => [{ name: "permission-system:auto-approve" }], sendUserMessage: (text: string) => host.sent.push(text.split(" ")[1]) });
		registerAfkState(host.pi as any, dir, (ctx: any, prompts) => prompts.includes("/skill:afk") || afkOn(ctx.sessionManager.getBranch()), registerAutoApprove(host.pi as any));
		host.fire("session_start");
		return host;
	};
	const { state, run, fire, queue, sent } = start([]);
	run("afk");
	const earlier = [...state.branch];
	fire("input", { text: "/skill:afk", streamingBehavior: "followUp" });
	queue(true);
	run("back");
	run("ctrl+shift+y");
	assert.deepEqual(sent, ["on", "off", "on"]);
	assert.deepEqual(start([...state.branch]).sent, ["on"]);
	assert.deepEqual(start(state.branch.filter((entry: any) => entry.customType !== "afk-mode")).sent, []);
	state.branch = state.branch.filter((entry: any) => entry.customType !== "afk-mode");
	fire("session_tree");
	state.branch = earlier;
	fire("session_tree");
	assert.deepEqual(sent.slice(3), ["off", "on"]);
});

test("/back keeps auto-approve on for forwarded asks until the forks live at /back finish, and a fork started after /back does not hold it", () => {
	const { dir } = setup();
	let live = ["a", "b"];
	const host = { ...fakePi([]), sent: [] as string[] };
	Object.assign(host.pi, { getCommands: () => [{ name: "permission-system:auto-approve" }], sendUserMessage: (text: string) => host.sent.push(text.split(" ").slice(1).join(" ")) });
	registerAfkState(host.pi as any, dir, (ctx: any) => afkOn(ctx.sessionManager.getBranch()), registerAutoApprove(host.pi as any, () => live));
	host.fire("session_start");
	host.run("afk");
	host.run("back");
	assert.deepEqual(host.sent, ["on", "off own"]);
	live = ["b", "c"];
	host.fire("agent_end");
	assert.deepEqual(host.sent, ["on", "off own"]);
	live = ["c"];
	host.fire("agent_end");
	host.fire("agent_end");
	assert.deepEqual(host.sent, ["on", "off own", "off forwarded"]);
	host.run("afk");
	live = [];
	host.run("back");
	assert.deepEqual(host.sent.slice(3), ["on", "off"]);
});

test("a /skill:afk prompt turns auto-approve on once, and later prompts while AFK send nothing more", () => {
	const { dir } = setup();
	const host = { ...fakePi([]), sent: [] as string[] };
	Object.assign(host.pi, { getCommands: () => [{ name: "permission-system:auto-approve" }], sendUserMessage: (text: string) => host.sent.push(text.split(" ")[1]) });
	const prompt = (text: string) => {
		host.fire("before_agent_start", { messageType: "user", prompt: text });
		host.state.branch.push({ type: "message", message: { role: "user", content: text } });
		host.fire("turn_end");
	};
	registerAfkState(host.pi as any, dir, (ctx: any, prompts) => afkOn([...ctx.sessionManager.getBranch(), ...prompts.map((content) => ({ type: "message", message: { role: "user", content } }))]), registerAutoApprove(host.pi as any));
	host.fire("session_start");
	prompt("/skill:afk fix the tests");
	prompt("keep going");
	assert.deepEqual(host.sent, ["on"]);
	host.run("back");
	assert.deepEqual(host.sent, ["on", "off"]);
});

test("a session with no UI stays off AFK, gets the headless notice once with auto-approve on and ask_user blocked, and /afk there turns AFK on and waits for its notice turn", async () => {
	const { dir, file } = setup();
	const host = { ...fakePi(["ask_user"], [], false), sent: [] as string[] };
	Object.assign(host.pi, { getCommands: () => [{ name: "permission-system:auto-approve" }], sendUserMessage: (text: string) => host.sent.push(text.split(" ")[1]) });
	registerAfkState(host.pi as any, dir, (ctx: any) => afkOn(ctx.sessionManager.getBranch()), registerAutoApprove(host.pi as any));
	host.fire("session_start");
	const result = host.fire("before_agent_start", { messageType: "user", prompt: "fix the tests" }) as any;
	assert.match(result.message.content, /^This session has no UI, and no user is watching it\. /);
	assert.doesNotMatch(result.message.content, /(MUST|SHOULD) (read|follow|load|run) the (afk|session-start|session-end) skill/);
	assert.deepEqual([host.sent, fs.existsSync(file("s1.pid")), (host.fire("tool_call", askUser) as any)?.block], [["on"], false, true]);
	host.fire("turn_end");
	assert.equal(host.fire("before_agent_start", { messageType: "user", prompt: "next" }), undefined);
	assert.deepEqual([fs.existsSync(file("s1.pid")), (host.fire("tool_call", askUser) as any)?.block], [false, true]);
	await host.run("afk");
	assert.deepEqual([host.state.idleWaits, fs.existsSync(file("s1.pid"))], [1, true]);
});

test("a session with a UI and PI_CONTEXT_HEADLESS=1 gets the headless notice at its first prompt", () => {
	const { dir } = setup();
	const host = fakePi(["ask_user"]);
	registerAfkState(host.pi as any, dir, (ctx: any) => afkOn(ctx.sessionManager.getBranch()));
	host.fire("session_start");
	process.env.PI_CONTEXT_HEADLESS = "1";
	try {
		assert.match((host.fire("before_agent_start", { messageType: "user", prompt: "fix the tests" }) as any).message.content, /^This session has no UI, and no user is watching it\. /);
	} finally {
		delete process.env.PI_CONTEXT_HEADLESS;
	}
});

test("a session with no UI keeps AFK off after /back, at its next prompt", async () => {
	const { dir, file } = setup();
	const host = fakePi(["ask_user"], [], false);
	registerAfkState(host.pi as any, dir, (ctx: any) => afkOn(ctx.sessionManager.getBranch()));
	host.fire("session_start");
	host.fire("before_agent_start", { messageType: "user", prompt: "fix the tests" });
	await host.run("back");
	assert.equal(host.fire("before_agent_start", { messageType: "user", prompt: "next" }), undefined);
	assert.equal(fs.existsSync(file("s1.pid")), false);
});

test("PI_CONTEXT_STATE_DIR moves the AFK state files and worktrees out of the agent dir", () => {
	const { dir } = setup();
	const state = tempDir("state");
	const previous = process.env.PI_CONTEXT_STATE_DIR;
	process.env.PI_CONTEXT_STATE_DIR = state;
	try {
		writeAfkState(dir, "s1", true);
		assert.ok(fs.existsSync(path.join(state, "afk", "s1.pid")));
		assert.equal(fs.existsSync(path.join(dir, "pi-context", "afk", "s1.pid")), false);
		assert.equal(maxLive(dir), 8);
		assert.equal(worktreesRoot(), path.join(state, "worktrees"));
	} finally {
		if (previous === undefined) delete process.env.PI_CONTEXT_STATE_DIR;
		else process.env.PI_CONTEXT_STATE_DIR = previous;
	}
});

test("the AFK notice carries the afk skill text unless the session context already holds it", () => {
	const { dir } = setup();
	fs.mkdirSync(path.join(dir, "skills", "afk"), { recursive: true });
	fs.writeFileSync(path.join(dir, "skills", "afk", "SKILL.md"), "---\nname: afk\n---\n# AFK\nKeep working.\n");
	const manager = SessionManager.inMemory();
	const { pi, state, run } = fakePi([], [], true, manager);
	registerAfkState(pi as any, dir, (ctx: any) => afkOn(ctx.sessionManager.getBranch()));
	const notice = () => (state.sent.at(-1) as any).content as string;
	run("afk");
	assert.match(notice(), /^The user is AFK\. MUST read and follow the afk skill\.\n\n<skill name="afk" location="[^"]+">\nReferences are relative to [^\n]+\.\n\n# AFK\nKeep working\.\n<\/skill>$/);
	const skillMessage = manager.appendMessage({ role: "user", content: notice(), timestamp: 0 });
	run("back");
	assert.match(notice(), new RegExp(`^The user is back\\..*Handover section.*\\n\\nThe afk skill text is in context above \\(entry ${skillMessage}\\)\\.$`));
	manager.appendCompaction("summary", manager.appendMessage({ role: "user", content: "later", timestamp: 0 }), 1);
	run("afk");
	assert.match(notice(), /<skill name="afk"/);
});

test("the afk notice shows one line, not the skill body, in the TUI", async () => {
	const { dir } = setup();
	fs.mkdirSync(path.join(dir, "skills", "afk"), { recursive: true });
	fs.writeFileSync(path.join(dir, "skills", "afk", "SKILL.md"), "---\nname: afk\n---\nSECRET BODY");
	const { pi, state, run } = fakePi([], [], true, SessionManager.inMemory());
	registerAfkState(pi as any, dir, () => false);
	await (run("afk") as any);
	const content = (state.sent[0] as any).content as string;
	assert.match(content, /SECRET BODY/);
	const shown = state.renderers["afk-notice"]({ content }, { expanded: true }, { fg: (_c: string, text: string) => text }).render(200).join("\n");
	assert.match(shown, /The user is AFK/);
	assert.doesNotMatch(shown, /SECRET BODY|<skill/);
});
