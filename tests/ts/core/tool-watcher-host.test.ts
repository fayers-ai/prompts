import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { describe, test } from "vitest";
import { toolFollowUp } from "../../../src/llm_prompts/prompts/pi/extensions/core/watch/tool-watcher.js";
import * as piChild from "../../../src/llm_prompts/prompts/pi/extensions/core/watch/pi-child.js";

const CORE = path.resolve(__dirname, "../../../src/llm_prompts/prompts/pi/extensions/core");
const model = { provider: "m", id: "1" };
const usage = (total: number) => ({ input: 1, output: 1, cost: { total } });
const tool = (name: string, budget = 0) => ({ name, label: name, after: "p", dry: false, budget, tools: [] }) as any;

function follow(runChild: (call: any) => Promise<any>, watchers: any[], overrides: Record<string, unknown> = {}) {
	const reports: any[] = [];
	const charges: any[] = [];
	const budgets = {
		watching: () => true,
		watcherModel: () => model,
		charge: (_watcher: any, call: any) => (charges.push(call), []),
		affordable: (_model: any, each: any[]) => each,
		stateOf: () => ({ spent: 1 }),
		...overrides,
	};
	const run = toolFollowUp({ on: () => {}, appendUsage: () => {} }, budgets as any, () => [{ name: "p" } as any, ...watchers], (_pi: any, name: string, _model: any, call: any) => reports.push([name, call]), runChild as any);
	return { run, reports, charges };
}

describe("tool watcher host runner", () => {
	test("the pi runner starts a pi child with the watcher's tools, prompt and extensions and an mcp.json for its servers", async () => {
		const dir = fs.mkdtempSync(path.join(os.tmpdir(), "twh-"));
		fs.writeFileSync(path.join(dir, "mcp.json"), JSON.stringify({ mcpServers: { memory: {}, other: {} } }));
		const fake = path.join(dir, "pi.sh");
		const argvFile = path.join(dir, "argv");
		fs.writeFileSync(fake, `#!/bin/sh\nprintf '%s\\n' "$@" > "$ARGV_FILE"\n`, { mode: 0o755 });
		process.env.PI_WATCHER_PI = fake;
		process.env.ARGV_FILE = argvFile;
		try {
			const factory = Object.entries(piChild).find(([name, value]) => typeof value === "function" && !/^toolWatcher/.test(name))?.[1] as (run: object) => (call: object) => Promise<any>;
			const watcher = { ...tool("t"), tools: ["mcp__memory__search"] };
			await factory({ agentDir: dir, extensions: ["/ext/a.js"] })({ watcher, model: "m/1", message: "the message", maxCost: 0 });
			const argv = fs.readFileSync(argvFile, "utf8").split("\n");
			const at = (flag: string) => argv[argv.indexOf(flag) + 1];
			assert.ok(argv.includes("-p") && argv.includes("--no-session"));
			assert.equal(at("--tools"), "mcp__memory__search");
			assert.ok(at("--system-prompt"));
			assert.deepEqual([argv[argv.indexOf("-e") + 1], argv[argv.lastIndexOf("-e") + 1]], ["builtin:mcp", "/ext/a.js"]);
			assert.ok(argv.includes("the message"));
			const mcp = JSON.parse(fs.readFileSync(path.join(dir, "pi-context", "tool-watcher", "t", ".pi", "mcp.json"), "utf8"));
			assert.deepEqual(mcp, { mcpServers: { other: { enabled: false }, memory: { exposure: "direct" } } });
		} finally {
			delete process.env.PI_WATCHER_PI;
			delete process.env.ARGV_FILE;
		}
	});

	test("toolFollowUp calls the host runner once for each due tool watcher with its model, message and max cost", async () => {
		const calls: any[] = [];
		const { run } = follow(async (call) => (calls.push(call), { usage: usage(0), text: "", texts: [] }), [tool("a", 5), tool("b")]);
		await run({ cwd: "/work" }, { name: "p" } as any, ["line"], "turn", []);
		assert.deepEqual(calls.map((call) => [call.watcher.name, call.model, call.maxCost]).sort(), [["a", "m/1", 4], ["b", "m/1", 0]]);
		assert.ok(calls.every((call) => typeof call.message === "string" && call.message.includes("line")));
	});

	test("a failure from the host runner is reported as a failed call with that reason", async () => {
		const { run, reports } = follow(async () => ({ usage: usage(0), text: "", texts: [], failure: "exit code 3: boom" }), [tool("a")]);
		const failures: string[] = [];
		await run({ cwd: "/work" }, { name: "p" } as any, ["line"], "turn", failures);
		assert.equal(reports[0][1].failure, "exit code 3: boom");
		assert.deepEqual(failures, ["a call failed: exit code 3: boom"]);
	});

	test("the cost in the host runner's usage is charged to the watcher", async () => {
		const { run, charges } = follow(async () => ({ usage: usage(0.75), text: "", texts: [] }), [tool("a")]);
		await run({ cwd: "/work" }, { name: "p" } as any, ["line"], "turn", []);
		assert.equal(charges[0].cost, 0.75);
	});

	test("only pi extension code imports the pi runner and the tool watcher imports no child_process", () => {
		const files = (dir: string): string[] => fs.readdirSync(dir, { withFileTypes: true }).flatMap((each) => (each.isDirectory() ? files(path.join(dir, each.name)) : [path.join(dir, each.name)]));
		const sources = files(CORE).filter((file) => /\.(js|ts)$/.test(file));
		const toolWatcher = fs.readFileSync(path.join(CORE, "watch", "tool-watcher.js"), "utf8");
		assert.doesNotMatch(toolWatcher, /child_process|pi-child/);
		assert.deepEqual(sources.filter((file) => /pi-child\.js/.test(fs.readFileSync(file, "utf8"))), []);
	});
});
