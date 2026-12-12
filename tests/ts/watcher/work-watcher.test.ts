import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { describe, test } from "node:test";
import { skipsTurn, watcherRegistry } from "../../../src/llm_prompts/prompts/pi/extensions/core/watcher/index.js";
import { loadExtension, makeEvents, tempDir, useEnv } from "../helpers.ts";

const FOUND = JSON.stringify({ new_ask: { quote: "fix the cache crash", confidence: 0.9 }, overlap_ask: null, overlap_issue: null, overlap_fork: null, overlap_task: null, untracked_task: null });

async function load(forks: object) {
	const agentDir = tempDir("work-watcher");
	fs.mkdirSync(path.join(agentDir, "pi-context"), { recursive: true });
	fs.writeFileSync(path.join(agentDir, "pi-context", "forks.json"), JSON.stringify({ workWatcher: true, workWatcherModel: "cheap/small", ...forks }));
	let calls = 0;
	const reply = { stopReason: "stop", content: [{ type: "text", text: FOUND }], usage: { input: 10, output: 5, cost: { total: 0.01 } } };
	const modelRegistry = { find: (provider: string, id: string) => ({ provider, id }), streamSimple: () => (calls++, { result: async () => reply }) };
	const events = makeEvents();
	const ext = await loadExtension("failure-watch", { agentDir, pi: { getSettings: () => ({}), events, appendUsage: () => {} }, ctx: { modelRegistry } as any });
	const turn = async (...extra: object[]) => {
		await ext.fire("message_end", { message: { role: "user", content: "fix the cache crash" } });
		for (const message of extra) await ext.fire("message_end", { message });
		await ext.fire("agent_before_settle", { entries: [] }, ext.ctx);
		await new Promise((resolve) => setImmediate(resolve));
	};
	const note = () => (ext.pi.sentMessages.splice(0) as [{ content: string }][]).map(([message]) => message.content).join("\n") || undefined;
	const shown = async () => (await ext.runCommand("watcher"), (ext.ctx as any).notices.at(-1)?.[0] as string);
	const reports = () => events.emitted.filter(([name]) => name === "maintenance-watcher:call").map(([, payload]) => payload);
	const appended = () => (ext.pi as any).appended as [string, unknown][];
	return { appended, calls: () => calls, turn, note, shown, reports };
}

describe("work watcher", () => {
	useEnv({ PI_CONTEXT_CHILD: undefined });
	const add = { role: "assistant", content: [{ type: "toolCall", name: "work", arguments: { action: "add", text: "fix it" } }] };

	test("is a built-in watcher over the four work sources, dry unless forks.json turns dry run off", () => {
		const find = (forks: Record<string, unknown>) => watcherRegistry((key) => forks[key]).find(({ name }) => name === "work")!;
		assert.deepEqual(find({}).context, ["work-asks", "forks", "memory-tasks", "github-issues", "tracked-projects"]);
		assert.equal(find({}).label, "Work watcher");
		assert.equal(find({}).isolate, false);
		assert.deepEqual(find({}).kinds.map(([key]) => key), ["new_ask", "overlap_ask", "overlap_issue", "overlap_fork", "overlap_task", "untracked_task"]);
		assert.equal(find({}).dry, true);
		assert.equal(find({ workWatcherDryRun: false }).dry, false);
		assert.equal(watcherRegistry((key) => (key === "watchers" ? [{ name: "x", flags: { a: "b" }, dryRun: true }] : undefined)).find(({ name }) => name === "x")!.dry, true);
	});

	test("skips a turn that holds a work add", () => {
		const work = watcherRegistry(() => undefined).find(({ name }) => name === "work")!;
		assert.equal(skipsTurn(work, 'user: hi\nassistant: call work {"action":"add","text":"x"}'), true);
		assert.equal(skipsTurn(work, 'call work {"action":"list"}'), false);
	});

	test("skips a turn that links work or whose codemode script adds or links work", () => {
		const work = watcherRegistry(() => undefined).find(({ name }) => name === "work")!;
		assert.equal(skipsTurn(work, 'assistant: call work {"action":"link","key":"x","link":"o/r#1"}'), true);
		const codemode = (code: string) => `assistant: call codemode ${JSON.stringify({ code })}`;
		assert.equal(skipsTurn(work, codemode('await tools.work({ action: "add", text: "x" });')), true);
		assert.equal(skipsTurn(work, codemode("const a = 1;\nawait tools.work({ key: 'x', action: 'link', link: 'o/r#1' });")), true);
		assert.equal(skipsTurn(work, codemode('await tools.work({ action: "list" });')), false);
	});

	test("in dry run logs each finding as would: in /watcher and telemetry and sends no note", async () => {
		const { turn, note, shown, reports, calls } = await load({});
		await turn();
		assert.equal(calls(), 1);
		assert.equal(note(), undefined);
		assert.match(await shown(), /Work watcher: on \(dry run\).*\n- would: work add: "fix the cache crash"/);
		assert.equal((reports()[0] as any).outcome, "would");
	});

	test("with dry run off sends the finding as a note", async () => {
		const { turn, note } = await load({ workWatcherDryRun: false });
		await turn();
		assert.match(note() ?? "", /- work add: "fix the cache crash"/);
	});

	test("makes no call for a turn that already holds a work add", async () => {
		const { turn, calls } = await load({});
		await turn(add);
		assert.equal(calls(), 0);
	});

	test("writes a custom watcher's session entry only when it is not in dry run", async () => {
		const custom = { name: "cw", flags: { new_ask: "x." }, sessionEntry: "cw-entries", model: "cheap/small" };
		const dry = await load({ watchers: [{ ...custom, dryRun: true }] });
		await dry.turn();
		assert.ok(!dry.appended().some(([type]) => type === "cw-entries"));
		const live = await load({ watchers: [custom] });
		await live.turn();
		assert.ok(live.appended().some(([type]) => type === "cw-entries"));
	});

	test("keeps only the flags that forks.json names, with its labels and no work-asks source", () => {
		const find = watcherRegistry((key) => ({ workWatcher: true, workWatcherFlags: { overlap_fork: "reuse the fork" } })[key as "workWatcher"]).find(({ name }) => name === "work")!;
		assert.deepEqual(find.kinds, [["overlap_fork", "reuse the fork"]]);
		assert.deepEqual(find.context, ["forks", "memory-tasks", "github-issues"]);
	});
});
