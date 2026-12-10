import assert from "node:assert/strict";
import { test } from "node:test";
import { forksAgentDir, loadExtension } from "../helpers.ts";

const theme = { fg: (_color: string, text: string) => text, bold: (text: string) => text };
const lines = (component: any, width = 80) => component.render(width).map((line: string) => line.trimEnd());

const messages = [
	{ role: "user", content: [{ type: "text", text: "fix it" }] },
	{ role: "assistant", content: [{ type: "toolCall", id: "1", name: "bash", arguments: {} }] },
	{ role: "toolResult", toolCallId: "1", toolName: "bash", content: [{ type: "text", text: "ok" }] },
	{ role: "toolResult", toolCallId: "2", toolName: "read", content: [{ type: "text", text: "file" }] },
	{ role: "assistant", content: [{ type: "text", text: "Fixed the bug.\nMore detail here." }] },
];

test("a finished turn gets a one-line summary that lists its tools when expanded, and collapsed tool rows show only their call", async () => {
	const ext = await loadExtension("collapse-turns/index", { agentDir: forksAgentDir({ collapseTurns: true }) });
	await ext.fire("agent_start");
	await ext.fire("agent_end", { messages });

	const [[type, data]] = ext.pi.appended;
	const render = ext.pi.entryRenderers[type];
	assert.match(lines(render({ data }, { expanded: false }, theme)).join("\n"), /^\u25b8 2 tools \u00b7 \d+s \u00b7 Fixed the bug\.$/);
	assert.deepEqual(lines(render({ data }, { expanded: true }, theme)).slice(1), ["  bash, read"]);
	assert.equal(lines(render({ data }, { expanded: false }, theme), 12).length, 1);

	const base = { renderResult: () => ({ render: () => ["full output"] }) };
	const renderers = ext.pi.toolRenderers[0]("bash", () => base);
	const result = { content: [{ type: "text", text: "full output" }] };
	assert.deepEqual(renderers.renderResult(result, { expanded: false }, theme, { isError: false }).render(80), []);
	assert.deepEqual(renderers.renderResult(result, { expanded: true }, theme, { isError: false }).render(80), ["full output"]);
	assert.deepEqual(renderers.renderResult(result, { expanded: false }, theme, { isError: true }).render(80), ["full output"]);
});

test("does nothing unless the setting is on", async () => {
	const ext = await loadExtension("collapse-turns/index", { agentDir: forksAgentDir() });
	await ext.fire("agent_start");
	await ext.fire("agent_end", { messages });
	assert.deepEqual(ext.pi.appended, []);
	assert.deepEqual(ext.pi.toolRenderers, []);
});
