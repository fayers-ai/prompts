import "../helpers.ts";
import assert from "node:assert/strict";
import { test, vi } from "vitest";
import { registerForkList } from "../../../src/llm_prompts/prompts/pi/extensions/pi-context/forks/list.ts";
import { LiveView } from "../../../src/llm_prompts/prompts/pi/extensions/pi-context/live-view.ts";
import { Registry, type Run } from "../../../src/llm_prompts/prompts/pi/extensions/pi-context/registry.ts";

delete process.env.PI_CONTEXT_CHILD;

const MINUTE = 60_000;

/** The text the fork_list tool returns for `runs`, after `events` reach the live view of run `r1`. */
async function listed(runs: Run[], events: object[] = []) {
	const registry = new Registry();
	const view = new LiveView(registry);
	let listener: ((record: any) => void) | undefined;
	for (const run of runs) registry.start(run);
	view.watch("r1", { watch: (watcher) => ((listener = watcher), () => (listener = undefined)) });
	for (const event of events) listener?.(event);
	const tools: Record<string, any> = {};
	registerForkList({ registerTool: (tool: any) => (tools[tool.name] = tool) } as any, view, registry);
	const result = await tools.fork_list.execute("c", {}, undefined, undefined, {});
	return result.content[0].text as string;
}

test("fork_list shows each running, queued and finished fork on one line", async (t) => {
	vi.useFakeTimers({ toFake: ["Date"], now: 10 * MINUTE });
	t.onTestFinished(() => void vi.useRealTimers());
	const text = await listed(
		[
			{ id: "r1", name: "fixer", role: "writer", agent: "worker", model: "prov/claude-sonnet-5", state: "running", task: "t", work: "fix-x\nand more", startedAt: 8 * MINUTE + 55_000, turnsUsed: 4, lastRequestAt: MINUTE, worktree: "/w/fixer", branch: "fix-x" },
			{ id: "r2", name: "waiting", role: "reader", state: "running", task: "t", startedAt: 9 * MINUTE, queued: { message: "m", resume: false } },
			{ id: "r3", name: "scout", role: "reader", state: "done", task: "t", startedAt: 2 * MINUTE, endedAt: 5 * MINUTE, lastRequestAt: 8 * MINUTE, context: 90_000 },
		],
		[
			{ type: "message_end", message: { role: "assistant", content: [], usage: { input: 1_000, cacheRead: 40_000, output: 500 } } },
			{ type: "tool_execution_start", toolName: "bash", args: { command: "just" } },
		],
	);
	assert.equal(
		text,
		[
			"fixer [writer \u00b7 worker \u00b7 sonnet] running \u00b7 4 turns \u00b7 1m05s \u00b7 ctx 42k \u00b7 cache 5m \u00b7 ask fix-x and more \u00b7 last bash: just \u00b7 /w/fixer (fix-x)",
			"waiting [reader \u00b7 warm] queued \u00b7 1m00s",
			"scout [reader \u00b7 warm] done \u00b7 3m00s \u00b7 ctx 90k \u00b7 cache 3m",
		].join("\n"),
	);
});

test("fork_list says so when there is no fork", async () => {
	assert.equal(await listed([]), "no forks");
});

test("fork_list shows every live fork but only the latest finished ones, with a count of the rest", async (t) => {
	vi.useFakeTimers({ toFake: ["Date"], now: 100 * MINUTE });
	t.onTestFinished(() => void vi.useRealTimers());
	const finished = Array.from({ length: 7 }, (_, index): Run => ({ id: `d${index}`, name: `old${index}`, role: "reader", state: "done", task: "t", startedAt: index * MINUTE, endedAt: (index + 1) * MINUTE }));
	const lines = (await listed([{ id: "r1", name: "busy", role: "reader", state: "running", task: "t", startedAt: 99 * MINUTE }, ...finished])).split("\n");
	assert.deepEqual(
		lines.map((line) => line.split(" ")[0]),
		["busy", "old2", "old3", "old4", "old5", "old6", "..."],
	);
	assert.equal(lines.at(-1), "... 2 older finished forks");
});

test("fork_list names a fork that did not start and how to retry it", async () => {
	const { keepFailedStart, takeRetry } = await import("../../../src/llm_prompts/prompts/pi/extensions/pi-context/forks/retry.ts");
	keepFailedStart("lost", { task: "t" }, "/nonexistent-files", new Error("boom"));
	try {
		const registry = new Registry();
		const view = new LiveView(registry);
		const tools: Record<string, any> = {};
		registerForkList({ registerTool: (tool: any) => (tools[tool.name] = tool) } as any, view, registry);
		const text = "lost did not start. Call fork_resume lost with no task to retry it as the same fork call";
		assert.equal((await tools.fork_list.execute("c", {}, undefined, undefined, {})).content[0].text, text);
		assert.equal((await tools.fork_list.execute("c", { name: "lost" }, undefined, undefined, {})).content[0].text, text);
	} finally {
		takeRetry("lost");
	}
});
