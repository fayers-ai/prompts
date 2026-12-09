import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { describe, test } from "node:test";
import { loadExtension, makeEvents, tempDir, useEnv } from "../helpers.ts";

const FINDINGS = {
	frustration: { quote: "why is this broken again", confidence: 0.9 },
	ignored_issue: null,
	setup_problem: { quote: "hook server closed the connection", confidence: 0.4 },
	memory_candidates: [{ quote: "always use uv", confidence: 0.8 }],
};

async function load(forks: object, held = false, cost?: object, text = JSON.stringify(FINDINGS), usage: object = { input: 120, output: 30, cost: { total: 0.01 } }) {
	const agentDir = tempDir("watcher-agent");
	fs.mkdirSync(path.join(agentDir, "pi-context"), { recursive: true });
	fs.writeFileSync(path.join(agentDir, "pi-context", "forks.json"), JSON.stringify({ maintenance: true, ...forks }));
	const calls: { model: unknown; context: { messages: { content: string }[] }; options: { maxTokens?: number; cacheRetention?: string } }[] = [];
	const releases: (() => void)[] = [];
	const reply = { stopReason: "stop", content: [{ type: "text", text }], usage };
	const modelRegistry = {
		find: (provider: string, id: string) => ({ provider, id, ...(cost && { cost }) }),
		streamSimple: (model: unknown, context: any, options: any) => (
			calls.push({ model, context, options }),
			{ result: () => (held ? new Promise((resolve) => releases.push(() => resolve(reply))) : Promise.resolve(reply)) }
		),
	};
	const events = makeEvents();
	const usages: unknown[] = [];
	const ext = await loadExtension("failure-watch", { agentDir, pi: { getSettings: () => ({}), events, appendUsage: (record: unknown) => void usages.push(record) }, ctx: { modelRegistry } as any });
	const turn = async (text: string, extra: object[] = []) => {
		await ext.fire("message_end", { message: { role: "user", content: text } });
		for (const message of extra) await ext.fire("message_end", { message });
		await ext.fire("message_end", { message: { role: "assistant", content: [{ type: "thinking", thinking: "secret" }, { type: "text", text: "On it." }, { type: "toolCall", name: "bash", arguments: { command: "ls" } }] } });
		await ext.fire("message_end", { message: { role: "toolResult", toolName: "bash", content: [{ type: "text", text: "a.txt" }] } });
		await ext.fire("agent_before_settle", { entries: [] }, ext.ctx);
		await new Promise((resolve) => setImmediate(resolve));
	};
	const release = async () => {
		for (const each of releases.splice(0)) each();
		await new Promise((resolve) => setImmediate(resolve));
	};
	const send = (message: object) => ext.fire("message_end", { message });
	const reports = () => events.emitted.filter(([name]) => name === "maintenance-watcher:call").map(([, payload]) => payload);
	const shown = async () => (await ext.runCommand("watcher"), (ext.ctx as any).notices.at(-1)?.[0] as string);
	const sent = () => ext.pi.sentMessages.splice(0) as [{ content: string }, { triggerTurn?: boolean }][];
	const note = async () => sent().map(([message]) => message.content).join("\n") || undefined;
	return { ext, calls, events, usages, shown, turn, send, release, reports, sent, note };
}

describe("maintenance watcher", () => {
	useEnv({ PI_CONTEXT_CHILD: undefined });

	test("makes no model call when the watcher is off", async () => {
		const { calls, turn, note } = await load({ watcherModel: "cheap/small" });
		await turn("why is this broken again");
		assert.equal(calls.length, 0);
		assert.equal(await note(), undefined);
	});

	test("makes one call per lead user turn and notes the findings over the threshold", async () => {
		const { calls, turn, note } = await load({ maintenanceWatcher: true, watcherModel: "cheap/small" });
		await turn("why is this broken again");
		assert.equal(calls.length, 1);
		assert.deepEqual(calls[0]!.model, { provider: "cheap", id: "small" });
		const sent = calls[0]!.context.messages[0]!.content;
		assert.match(sent, /why is this broken again[\s\S]*On it\.[\s\S]*bash[\s\S]*a\.txt/);
		assert.doesNotMatch(sent, /secret/);
		const shown = await note();
		assert.match(shown!, /frustration: "why is this broken again"/);
		assert.doesNotMatch(shown!, /memory candidate: "always use uv"/);
		assert.doesNotMatch(shown!, /hook server/);
		await new Promise((resolve) => setImmediate(resolve));
		await turn("next");
		assert.equal(calls.length, 2);
	});

	test("sends a finding at once as a saved message that wakes an idle lead", async () => {
		const { ext, turn, sent } = await load({ maintenanceWatcher: true, watcherModel: "cheap/small" });
		await turn("why is this broken again");
		const [[message, options], ...rest] = sent();
		assert.equal(rest.length, 0);
		assert.match(message.content, /frustration: "why is this broken again"/);
		assert.equal(options.triggerTurn, true);
		assert.equal(await ext.fire("before_agent_start", { prompt: "hi" }, ext.ctx), undefined);
	});

	test("sends a memory candidate without waking the lead", async () => {
		const { turn, sent } = await load({ maintenance: false, memoryWatcher: true, memoryWatcherModel: "cheap/small" });
		await turn("always use uv");
		const [[message, options], ...rest] = sent();
		assert.equal(rest.length, 0);
		assert.match(message.content, /memory candidate: "always use uv"/);
		assert.equal(options.triggerTurn, false);
	});

	test("reports each call's model, outcome, cost and tokens, and never the turn or findings", async () => {
		const { turn, reports } = await load({ maintenanceWatcher: true, watcherModel: "cheap/small" });
		await turn("why is this broken again");
		assert.deepEqual(reports(), [{ watcher: "maintenance", model: "cheap/small", outcome: "findings", cost: 0.01, inputTokens: 120, outputTokens: 30, findings: 1 }]);
	});

	test("drops a call that ends after a reload instead of using the stale pi", async () => {
		const { turn, release, events } = await load({ maintenanceWatcher: true, watcherModel: "cheap/small" }, true);
		await turn("why is this broken again");
		events.emit = () => {
			throw new Error("This extension ctx is stale after session replacement or reload.");
		};
		const rejections: unknown[] = [];
		const onRejection = (error: unknown) => rejections.push(error);
		process.on("unhandledRejection", onRejection);
		await release();
		await new Promise((resolve) => setImmediate(resolve));
		process.off("unhandledRejection", onRejection);
		assert.deepEqual(rejections, []);
	});

	test("reports a valid empty reply as clean and a reply that is not JSON as failed", async () => {
		const outcomes = [];
		for (const text of ["{}", '{"frustration": {"quote": "cut']) {
			const { turn, reports } = await load({ maintenanceWatcher: true, watcherModel: "cheap/small" }, false, undefined, text);
			await turn("first");
			outcomes.push(...reports().map((each: any) => each.outcome));
		}
		assert.deepEqual(outcomes, ["clean", "failed"]);
	});

	test("reports a call the budget skipped", async () => {
		const { turn, reports } = await load({ maintenanceWatcher: true, watcherModel: "cheap/small", watcherBudgetUsd: 0.5 }, false, { input: 0, output: 1000 });
		await turn("first");
		assert.deepEqual(reports(), [{ watcher: "maintenance", model: "cheap/small", outcome: "budget", cost: 0, inputTokens: 0, outputTokens: 0, findings: 0 }]);
	});

	test("says the watcher model is missing and never calls the main model", async () => {
		const { calls, turn, note } = await load({ maintenanceWatcher: true });
		await turn("hello");
		assert.equal(calls.length, 0);
		assert.match((await note())!, /watcher_model is not set/);
	});

	test("sends only user, assistant and tool result messages, each tool result capped as a whole", async () => {
		const { calls, turn } = await load({ maintenanceWatcher: true, watcherModel: "cheap/small" });
		const blocks = [1, 2, 3].map(() => ({ type: "text", text: "x".repeat(1500) }));
		await turn("hi", [{ role: "custom", customType: "failure-watch", content: "injected note" }, { role: "toolResult", toolName: "read", content: blocks }]);
		const sent = calls[0]!.context.messages[0]!.content;
		assert.doesNotMatch(sent, /injected note/);
		assert.ok(sent.split("x").length - 1 < 2000, "tool result is capped as a whole");
		assert.ok(calls[0]!.options.maxTokens);
	});

	test("sends each call without prompt caching", async () => {
		const { calls, turn } = await load({ maintenanceWatcher: true, watcherModel: "cheap/small" });
		await turn("hi");
		assert.equal(calls[0]!.options.cacheRetention, "none");
	});

	test("runs one call at a time and sends the delta that settled during it once the call ends", async () => {
		const { calls, turn, release } = await load({ maintenanceWatcher: true, watcherModel: "cheap/small" }, true);
		await turn("first");
		await turn("second");
		assert.equal(calls.length, 1);
		await release();
		assert.equal(calls.length, 2);
		assert.match(calls[1]!.context.messages[0]!.content, /second/);
		assert.doesNotMatch(calls[1]!.context.messages[0]!.content, /first/);
	});

	test("sends a call ending during an active turn only the delta up to the last settle", async () => {
		const { calls, turn, send, release } = await load({ maintenanceWatcher: true, watcherModel: "cheap/small" }, true);
		await turn("first");
		await turn("second");
		await send({ role: "user", content: "third" });
		await release();
		assert.equal(calls.length, 2);
		assert.match(calls[1]!.context.messages[0]!.content, /second/);
		assert.doesNotMatch(calls[1]!.context.messages[0]!.content, /third/);
		await release();
		await turn("fourth");
		assert.equal(calls.length, 3);
		assert.match(calls[2]!.context.messages[0]!.content, /third[\s\S]*fourth/);
	});

	test("counts each UTF-8 byte of the request as a token against the budget", async () => {
		const heavy = Array.from({ length: 10 }, () => ({ role: "assistant", content: "\u5b57".repeat(2000) }));
		const { calls, turn, note } = await load({ maintenanceWatcher: true, watcherModel: "cheap/small", watcherBudgetUsd: 0.03 }, false, { input: 1, output: 0 });
		await turn("first", heavy);
		assert.equal(calls.length, 0);
		assert.match((await note())!, /watcher_budget_usd is spent/);
	});

	test("skips a call whose most cost would overrun the budget", async () => {
		const { calls, turn, note } = await load({ maintenanceWatcher: true, watcherModel: "cheap/small", watcherBudgetUsd: 0.5 }, false, { input: 0, output: 1000 });
		await turn("first");
		assert.equal(calls.length, 0);
		assert.match((await note())!, /watcher_budget_usd is spent/);
	});

	test("stops and says so once the budget is spent", async () => {
		const { calls, turn, note } = await load({ maintenanceWatcher: true, watcherModel: "cheap/small", watcherBudgetUsd: 0.01 });
		await turn("first");
		assert.match((await note())!, /watcher_budget_usd is spent/);
		await turn("second");
		assert.equal(calls.length, 1);
		assert.doesNotMatch((await note()) ?? "", /budget/);
	});
});

describe("memory watcher", () => {
	useEnv({ PI_CONTEXT_CHILD: undefined });

	test("suggests memories with maintenance mode off, only when its own setting is on", async () => {
		const off = await load({ maintenance: false, memoryWatcherModel: "cheap/small" });
		await off.turn("always use uv");
		assert.equal(off.calls.length, 0);
		const { calls, turn, note, reports } = await load({ maintenance: false, memoryWatcher: true, memoryWatcherModel: "cheap/small" });
		await turn("always use uv");
		assert.equal(calls.length, 1);
		const shown = await note();
		assert.match(shown!, /memory candidate: "always use uv"/);
		assert.doesNotMatch(shown!, /frustration/);
		assert.deepEqual(reports(), [{ watcher: "memory", model: "cheap/small", outcome: "findings", cost: 0.01, inputTokens: 120, outputTokens: 30, findings: 1 }]);
	});

	test("shares one call with the maintenance watcher on the same model, splits its cost evenly and records its usage once", async () => {
		const { calls, turn, note, reports, usages } = await load({ maintenanceWatcher: true, watcherModel: "cheap/small", memoryWatcher: true, memoryWatcherModel: "cheap/small" });
		await turn("why is this broken again");
		assert.equal(calls.length, 1);
		assert.match((await note())!, /frustration[\s\S]*memory candidate/);
		assert.deepEqual(
			reports().map((each: any) => [each.watcher, each.cost, each.findings]),
			[
				["maintenance", 0.005, 1],
				["memory", 0.005, 1],
			],
		);
		assert.deepEqual(usages, [{ kind: "watcher", provider: "cheap", model: "small", usage: { input: 120, output: 30, cost: { total: 0.01 } }, note: "maintenance, memory" }]);
	});

	test("splits a shared call's tokens so the shares sum to the call's", async () => {
		const forks = { maintenanceWatcher: true, watcherModel: "cheap/small", memoryWatcher: true, memoryWatcherModel: "cheap/small" };
		const { turn, reports } = await load(forks, false, undefined, undefined, { input: 121, output: 31, cost: { total: 0.01 } });
		await turn("first");
		assert.deepEqual(
			reports().map((each: any) => [each.inputTokens, each.outputTokens]),
			[
				[60, 15],
				[61, 16],
			],
		);
	});

	test("stops only the watcher whose budget is spent, with one note", async () => {
		const { calls, turn, note } = await load({ maintenanceWatcher: true, watcherModel: "cheap/small", memoryWatcher: true, memoryWatcherModel: "cheap/tiny", memoryWatcherBudgetUsd: 0.01 });
		await turn("first");
		assert.equal(calls.length, 2);
		const shown = (await note())!;
		assert.equal(shown.match(/budget_usd is spent/g)?.length, 1);
		assert.match(shown, /memory\.watcher_budget_usd is spent/);
		await turn("second");
		assert.equal(calls.length, 3);
		assert.deepEqual(calls[2]!.model, { provider: "cheap", id: "small" });
		assert.doesNotMatch((await note()) ?? "", /budget/);
	});

	test("/watcher lists each watcher's spend and recent findings", async () => {
		const { turn, note, shown } = await load({ maintenanceWatcher: true, watcherModel: "cheap/small", watcherBudgetUsd: 2, memoryWatcher: true, memoryWatcherModel: "cheap/small" });
		await turn("why is this broken again");
		await note();
		const text = await shown();
		assert.match(text, /Maintenance watcher: on, \$0\.0050 spent of \$2\.00 over 1 call\n- frustration: "why is this broken again"/);
		assert.match(text, /Memory watcher: on, \$0\.0050 spent, no cap, over 1 call\n- memory candidate: "always use uv"/);
	});

	test("/watcher shows a watcher with no model as blocked, naming the setting", async () => {
		const { shown } = await load({ maintenance: false, memoryWatcher: true });
		assert.match(await shown(), /Memory watcher: blocked, memory\.watcher_model is not set, /);
	});
});

describe("watcher registry", () => {
	useEnv({ PI_CONTEXT_CHILD: undefined });
	const custom = { name: "forgetting", label: "Forgetting watcher", flags: { forgot_instruction: "the agent ignored an instruction it was given." }, model: "cheap/small" };

	test("runs a custom watcher from forks.json in the same call as a built-in one on its model", async () => {
		const text = JSON.stringify({ ...FINDINGS, forgot_instruction: { quote: "used pip", confidence: 0.9 } });
		const { calls, turn, note, reports } = await load({ maintenance: false, memoryWatcher: true, memoryWatcherModel: "cheap/small", watchers: [custom] }, false, undefined, text);
		await turn("always use uv");
		assert.equal(calls.length, 1);
		assert.match((calls[0]!.context as any).systemPrompt, /"forgot_instruction": F[\s\S]*forgot_instruction: the agent ignored an instruction it was given\./);
		assert.match((await note())!, /memory candidate: "always use uv"[\s\S]*forgot instruction: "used pip"/);
		assert.deepEqual(reports().map((each: any) => each.watcher), ["memory", "forgetting"]);
	});

	test("skips a custom watcher with maintenance scope outside maintenance mode, or one that is off", async () => {
		const { calls, turn } = await load({ maintenance: false, watchers: [{ ...custom, scope: "maintenance" }, { ...custom, name: "off", enabled: false }] });
		await turn("hi");
		assert.equal(calls.length, 0);
	});

	test("shows each watcher's findings as a UI notice when they arrive", async () => {
		const { ext, turn } = await load({ maintenance: false, memoryWatcher: true, memoryWatcherModel: "cheap/small" });
		await turn("always use uv");
		assert.deepEqual((ext.ctx as any).notices, [['Memory watcher flagged:\n- memory candidate: "always use uv"', "warning"]]);
	});

	test("saves the findings of each watcher with a session entry type as one entry of that type", async () => {
		const text = JSON.stringify({ ...FINDINGS, forgot_instruction: { quote: "used pip", confidence: 0.9 } });
		const forks = { maintenanceWatcher: true, watcherModel: "cheap/small", memoryWatcher: true, memoryWatcherModel: "cheap/small", watchers: [{ ...custom, sessionEntry: "forgetting-findings" }] };
		const { ext, turn } = await load(forks, false, undefined, text);
		await turn("always use uv");
		assert.deepEqual(
			ext.pi.appended.filter(([type]) => type !== "watcher-state"),
			[
				["memory-candidates", { findings: [{ kind: "memory_candidates", quote: "always use uv" }] }],
				["forgetting-findings", { findings: [{ kind: "forgot_instruction", quote: "used pip" }] }],
			],
		);
	});

	test("/watcher keeps each watcher's spend, calls and findings across a reload", async () => {
		const forks = { maintenance: false, memoryWatcher: true, memoryWatcherModel: "cheap/small" };
		const first = await load(forks);
		await first.turn("always use uv");
		const saved = first.ext.pi.appended.filter(([type]) => type === "watcher-state").at(-1)!;
		const second = await load(forks);
		const branch = [{ type: "custom", customType: saved[0], data: saved[1] }];
		await second.ext.fire("session_start", { reason: "reload" }, { ...second.ext.ctx, sessionManager: { ...(second.ext.ctx as any).sessionManager, getBranch: () => branch } });
		assert.match(await second.shown(), /Memory watcher: on, \$0\.0100 spent, no cap, over 1 call\n- memory candidate: "always use uv"/);
	});
});
