import assert from "node:assert/strict";
import { describe, test } from "vitest";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { eventually, forksAgentDir, loadExtension, renderWidget } from "./helpers.ts";
import { panel } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/panel.ts";
// @ts-ignore js module
import { toolFollowUp } from "../../src/llm_prompts/prompts/pi/extensions/core/watch/tool-watcher.js";
// @ts-ignore js module
import { watcherState, watcherStatus } from "../../src/llm_prompts/prompts/pi/extensions/core/watcher/state.js";
// @ts-ignore js module
import { watcherPanelRows } from "../../src/llm_prompts/prompts/pi/extensions/core/watcher/footer.js";

const row = (name: string, over: object = {}) => ({ name, state: "on" as "on" | "off" | "spent" | "blocked" | "dry", running: false, spent: 0, found: 0, ...over });

describe("watcherPanelRows", () => {
	test("gives one labelled row per watcher that needs attention", () => {
		const rows = watcherPanelRows([row("memory", { running: true }), row("frustration", { spent: 0.0123, found: 2 }), row("work", { state: "dry" }), row("a", { state: "off" }), row("b", { state: "spent", spent: 1 }), row("c", { state: "blocked" })]);
		assert.deepEqual(rows, [
			{ label: "memory", text: "running" },
			{ label: "frustration", text: "2 found \u00b7 $0.0123" },
			{ label: "b", text: "spent \u00b7 $1.0000" },
			{ label: "c", text: "blocked" },
		]);
	});
	test("is undefined when no watcher needs attention", () => {
		assert.equal(watcherPanelRows([row("a"), row("b", { state: "dry" }), row("c", { state: "off" })]), undefined);
	});
	test("renders in the panel style of the Work and Pending asks widgets", () => {
		const rows = watcherPanelRows([row("memory", { running: true }), row("frustration", { spent: 0.0123, found: 2 })])!;
		const lines = renderWidget(panel(() => ({ title: "Watchers", meta: String(rows.length), rows })));
		assert.deepEqual(lines, ["Watchers \u00b7 2", " memory       running", " frustration  2 found \u00b7 $0.0123"]);
	});
});

describe("watcherState", () => {
	test("gives one code per state and the /watcher text from it", () => {
		const cases: [boolean, boolean, boolean, string | undefined, string, string][] = [
			[false, true, true, undefined, "spent", "budget spent"],
			[false, false, false, undefined, "off", "off"],
			[false, false, true, "no model", "blocked", "blocked, no model"],
			[true, false, true, undefined, "dry", "on (dry run)"],
			[false, false, true, undefined, "on", "on"],
		];
		for (const [dry, exhausted, watching, problem, code, text] of cases) {
			const state = watcherState({ dry } as any, exhausted, watching, problem);
			assert.deepEqual([state, watcherStatus(state, problem)], [code, text]);
		}
	});
});

describe("tool watcher in the status bar", () => {
	test("marks a tool watcher running during its child and refreshes after its charge", async () => {
		const dir = fs.mkdtempSync(path.join(os.tmpdir(), "tw-"));
		const fake = path.join(dir, "pi.sh");
		fs.writeFileSync(fake, "#!/bin/sh\nwhile [ ! -e \"$GATE\" ]; do sleep 0.05; done\n", { mode: 0o755 });
		process.env.PI_WATCHER_PI = fake;
		process.env.GATE = path.join(dir, "gate");
		try {
			const [parent, tool] = [{ name: "p" } as any, { name: "t", label: "T", after: "p", dry: false, budget: 0, tools: [] } as any];
			const [running, seen] = [new Set<string>(), [] as string[]];
			const model = { provider: "m", id: "1" };
			let charged = false;
			const refresh = () => seen.push(`${[...running].join()}|${charged}`);
			const follow = toolFollowUp({ on: () => {}, appendUsage: () => {} }, { watching: () => true, watcherModel: () => model, charge: () => { charged = true; return []; }, affordable: () => [tool], stateOf: () => ({ spent: 0 }), running, refresh }, () => [parent, tool], () => {}, () => ({ agentDir: dir, extensions: [] }));
			const done = follow({ cwd: dir }, parent, ["line"], "turn", []);
			await eventually(() => seen.includes("t|false"));
			fs.writeFileSync(process.env.GATE, "");
			await done;
			assert.equal(seen.at(-1), "|true");
		} finally {
			delete process.env.PI_WATCHER_PI;
			delete process.env.GATE;
		}
	});
});

describe("watcher footer in the session", () => {
	test("shows a watcher as on, running during its call, then with its finding and spend", async () => {
		const model = { provider: "m", id: "1", cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0 } };
		let release = () => {};
		const gate = new Promise<void>((resolve) => { release = resolve; });
		const reply = JSON.stringify({ fa: { quote: "hi", confidence: 1 } });
		const streamSimple = () => ({ result: async () => { await gate; return { role: "assistant", content: [{ type: "text", text: reply }], stopReason: "stop", usage: { input: 1, output: 1, cost: { total: 0.25 } } }; } });
		const ext = await loadExtension("failure-watch", { agentDir: forksAgentDir({ watchers: [{ name: "a", flags: { fa: "x" }, model: "m/1" }] }), pi: { appendUsage: () => {} }, ctx: { modelRegistry: { find: () => model, streamSimple } } as any });
		const last = () => renderWidget(ext.ctx.widgets.filter(([key]) => key === "watchers").at(-1)?.[1])?.join("\n");
		await ext.fire("session_start", { reason: "startup" }, ext.ctx);
		assert.equal(last(), undefined);
		await ext.fire("message_end", { message: { role: "user", content: "hi" } }, ext.ctx);
		await ext.fire("agent_before_settle", {}, ext.ctx);
		
		await eventually(() => last() === "Watchers \u00b7 1 \u00b7 ctrl+shift+e expands");
		await ext.pi.shortcuts["ctrl+shift+e"].handler(ext.ctx);
		await eventually(() => / a +running/.test(last() ?? ""));
		release();
		
		await eventually(() => /Watchers \u00b7 1\n a +1 found \u00b7 \$0\.2500/.test(last() ?? ""));
		await ext.pi.shortcuts["ctrl+shift+e"].handler(ext.ctx);
		assert.equal(last(), "Watchers \u00b7 1 \u00b7 ctrl+shift+e expands");
	});
	test("refreshes on turn_end, so a state change between calls shows", async () => {
		const ext = await loadExtension("failure-watch", { agentDir: forksAgentDir({ watchers: [{ name: "a", flags: { fa: "x" }, model: "m/1" }] }), pi: { appendUsage: () => {} }, ctx: { modelRegistry: { find: () => ({ provider: "m", id: "1" }) } } as any });
		await ext.fire("session_start", { reason: "startup" }, ext.ctx);
		const count = () => ext.ctx.widgets.filter(([key]) => key === "watchers").length;
		const before = count();
		await ext.fire("turn_end", {}, ext.ctx);
		assert.equal(count(), before + 1);
	});
});
