import assert from "node:assert/strict";
import { test } from "node:test";
import { registerBackgroundHooks, Background, RECENT_RUNS_KEPT } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/background.ts";
import { Registry, registryOf, type Run } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/registry.ts";
import { loadExtension } from "./helpers.ts";

const run = (id: string): Run => ({ id, name: id, role: "reader", state: "running", task: "a long task", startedAt: 1 });

function boot() {
	const handlers: Record<string, (event: any, ctx: any) => any> = {};
	const appended: Record<string, any>[] = [];
	const pi = { on: (event: string, handler: any) => (handlers[event] = handler), sendMessage: () => undefined, appendEntry: (_type: string, data: any) => appended.push(data) };
	const registry = new Registry();
	registerBackgroundHooks(pi as any, new Background(pi as any, registry), registry);
	const session = (...records: Record<string, any>[]) => ({ hasUI: true, isIdle: () => true, sessionManager: { getEntries: () => records.map((data) => ({ type: "custom", customType: "pi-context-run", data })) } });
	return { handlers, appended, registry, session };
}

test("a later save holds only the changed fields and none where nothing changed", () => {
	const { handlers, appended, registry, session } = boot();
	handlers.session_start({ reason: "startup" }, session());
	registry.start(run("a"));
	registry.update("a", { state: "landing" });
	registry.update("a", { state: "landing" });
	assert.equal(appended.length, 2);
	assert.deepEqual(appended[1], { id: "a", delta: true, state: "landing" });
});

test("restore merges partial records into the full one, and old full records still restore", () => {
	const { handlers, registry, session } = boot();
	handlers.session_start({ reason: "startup" }, session({ ...run("a"), state: "done", files: "f" }, { id: "a", unread: true }, { ...run("b"), unread: true }));
	assert.equal(registry.get("a")?.unread, true);
	assert.equal(registry.get("a")?.task, "a long task");
	assert.equal(registry.get("b")?.unread, true);
});

test("a result read after a reload is not delivered again after the next reload", async () => {
	const stored: [string, unknown][] = [];
	const start = async (reason: string) => {
		const ext = await loadExtension("pi-context/index", { pi: { appended: stored } });
		const entries = () => JSON.parse(JSON.stringify(stored)).map(([customType, data]: [string, unknown]) => ({ type: "custom", customType, data }));
		ext.ctx.sessionManager = { ...ext.ctx.sessionManager, getEntries: entries, getBranch: entries };
		await ext.fire("session_start", { reason });
		return ext;
	};
	const turn = { systemPromptOptions: { skills: [] } };
	const first = await start("startup");
	registryOf().start(run("a"));
	registryOf().update("a", { state: "done", unread: "[fork a done] report" });
	await first.fire("session_shutdown", { reason: "reload" });
	const second = await start("reload");
	assert.match((await second.fire("before_agent_start", turn)).message.content, /report/);
	await second.fire("agent_settled", { aborted: false });
	await second.fire("session_shutdown", { reason: "reload" });
	const third = await start("reload");
	assert.equal(await third.fire("before_agent_start", turn), undefined);
	registryOf().restore([]);
});

test("a cleared field survives the JSON round trip of the session file", () => {
	const { handlers, appended, registry, session } = boot();
	handlers.session_start({ reason: "startup" }, session());
	registry.start({ ...run("a"), unread: "digest" });
	registry.update("a", { unread: undefined });
	const stored = JSON.parse(JSON.stringify(appended));
	handlers.session_start({ reason: "startup" }, session(...stored));
	assert.equal(registry.get("a")?.unread, undefined);
});

test("a new session keeps an unread run older than the newest ones, so its result still arrives", () => {
	const { handlers, registry, session } = boot();
	const runs = Array.from({ length: RECENT_RUNS_KEPT + 1 }, (_, index) => ({ ...run(`r${index}`), state: "done", unread: "u" }));
	handlers.session_start({ reason: "startup" }, session(...runs));
	assert.equal(registry.get("r0")?.unread, "u");
});
