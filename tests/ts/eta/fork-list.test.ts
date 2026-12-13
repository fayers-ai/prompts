import assert from "node:assert/strict";
import { test } from "node:test";
import { tempDir, useEnv } from "../helpers.ts";
import { WRITER_ETA_KEY, writeTable } from "./table-file.ts";
import { Registry } from "../../../src/llm_prompts/prompts/pi/extensions/pi-context/registry.ts";
import { registerForkList } from "../../../src/llm_prompts/prompts/pi/extensions/pi-context/forks/list.ts";
import { LiveView } from "../../../src/llm_prompts/prompts/pi/extensions/pi-context/live-view.ts";

let state: string;
useEnv(() => ({ XDG_STATE_HOME: (state = tempDir("fork-list-eta-state")), PI_CONTEXT_CHILD: undefined }));

const listed = async (registry: Registry) => {
	const tools: Record<string, any> = {};
	registerForkList({ registerTool: (tool: any) => (tools[tool.name] = tool) } as any, new LiveView(), registry);
	return (await tools.fork_list.execute("l", {}, undefined, undefined, {})).content[0].text as string;
};

test("fork_list shows the ETA of a live fork, and over p80 once it ran past the p80 minutes of its start estimate", async () => {
	writeTable(state);
	const registry = new Registry();
	const eta = { key: WRITER_ETA_KEY, minutes: 12.4, p80Minutes: 20 };
	registry.start({ id: "a", name: "fresh", role: "writer", eta, state: "running", task: "t", startedAt: Date.now() });
	registry.start({ id: "b", name: "late", role: "writer", eta, state: "running", task: "t", startedAt: Date.now() - 21 * 60_000 });
	const text = await listed(registry);
	assert.match(text, /^fresh \[writer .*\] running \u00b7 .*eta ~12m 40t 1\.2M/m);
	assert.match(text, /^late \[writer .*\] running \u00b7 .*eta over p80/m);
});

test("fork_list shows no ETA for a finished fork", async () => {
	writeTable(state);
	const registry = new Registry();
	registry.start({ id: "a", name: "gone", role: "writer", eta: { key: WRITER_ETA_KEY }, state: "done", task: "t", startedAt: Date.now() - 1000, endedAt: Date.now() });
	assert.doesNotMatch(await listed(registry), /eta/);
});
