import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { test } from "node:test";
import { registerForkList } from "../../../src/llm_prompts/prompts/pi/extensions/pi-context/forks/list.ts";
import { LiveView } from "../../../src/llm_prompts/prompts/pi/extensions/pi-context/live-view.ts";
import { Registry } from "../../../src/llm_prompts/prompts/pi/extensions/pi-context/registry.ts";
import { tempDir } from "../helpers.ts";

delete process.env.PI_CONTEXT_CHILD;

const message = (id: string, body: object) => ({ type: "message", id, message: body });

test("fork_list with a name shows the fork's recent calls and output, and whether each steer reached it", async () => {
	const files = tempDir("fork-activity");
	fs.writeFileSync(path.join(files, "handshake.json"), JSON.stringify({ role: "reader", inherited: "lead-1" }));
	const entries = [
		{ type: "session", id: "h" },
		message("lead-1", { role: "user", content: "lead secret" }),
		message("f1", { role: "user", content: "find the bug" }),
		message("f2", { role: "assistant", content: [{ type: "text", text: "Looking." }, { type: "toolCall", id: "c1", name: "bash", arguments: { command: "rg bug" } }] }),
		message("f3", { role: "toolResult", toolName: "bash", content: [{ type: "text", text: "src/a.ts:1: bug" }] }),
		message("f4", { role: "user", content: "also check b.ts" }),
	];
	fs.writeFileSync(path.join(files, "seed.jsonl"), entries.map((entry) => JSON.stringify(entry)).join("\n") + "\n");
	const registry = new Registry();
	registry.start({ id: "r1", name: "scout", role: "reader", state: "running", task: "t", startedAt: 1_000, files, held: ["use rg"] });
	const tools: Record<string, any> = {};
	registerForkList({ registerTool: (tool: any) => (tools[tool.name] = tool) } as any, new LiveView(registry), registry);
	const text = (await tools.fork_list.execute("c", { name: "scout" }, undefined, undefined, {})).content[0].text as string;
	assert.ok(!text.includes("lead secret"));
	for (const line of ["> find the bug", "Looking.", "\u2192 bash: rg bug", "src/a.ts:1: bug", "> [received] also check b.ts", "[not received yet] use rg"]) assert.ok(text.includes(line), `${line}\n${text}`);
	await assert.rejects(tools.fork_list.execute("c", { name: "nobody" }, undefined, undefined, {}), /no fork nobody/);
});
