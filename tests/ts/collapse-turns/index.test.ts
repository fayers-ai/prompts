import assert from "node:assert/strict";
import { test } from "node:test";
import { readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { forksAgentDir, loadExtension } from "../helpers.ts";

const theme = { fg: (_color: string, text: string) => text, bold: (text: string) => text, bg: (_color: string, text: string) => text };
const lines = (component: any, width = 80) => component.render(width).map((line: string) => line.trimEnd());

const messages = [
	{ role: "user", content: [{ type: "text", text: "fix it" }] },
	{ role: "assistant", content: [{ type: "toolCall", id: "1", name: "bash", arguments: {} }] },
	{ role: "toolResult", toolCallId: "1", toolName: "bash", content: [{ type: "text", text: "ok" }] },
	{ role: "toolResult", toolCallId: "2", toolName: "read", content: [{ type: "text", text: "file" }] },
	{ role: "assistant", content: [{ type: "text", text: "Fixed the bug.\nMore detail here." }] },
];

async function load() {
	const ext = await loadExtension("collapse-turns/index", { agentDir: forksAgentDir({ collapseTurns: true }) });
	const ui = { ...ext.ctx.ui, expanded: false, hiddenThinkingLabel: undefined as string | undefined };
	Object.assign(ui, {
		getToolsExpanded: () => ui.expanded,
		setToolsExpanded: (expanded: boolean) => void (ui.expanded = expanded),
		setHiddenThinkingLabel: (label?: string) => void (ui.hiddenThinkingLabel = label),
	});
	const ctx = ext.makeCtx({ ui });
	const appended = ext.pi.appended as [string, any][];
	return { ext, ui, ctx, appended };
}

test("runs before the agent settles add up to one summary line with no reply text, and a click on it opens only its batch, with thinking", async () => {
	const { ext, ui, ctx, appended } = await load();
	await ext.fire("session_start", {}, ctx);
	assert.equal(ui.hiddenThinkingLabel, "");
	await ext.fire("agent_start", {}, ctx);
	await ext.fire("agent_end", { messages: messages.slice(0, 3) }, ctx);
	assert.equal(appended.length, 0);
	await ext.fire("agent_start", {}, ctx);
	const reply = { role: "assistant", content: [{ type: "text", text: "\u{1F98E}\n\u{1F6F0}\uFE0F > #u167\nDone, it works." }] };
	await ext.fire("agent_end", { messages: [messages[3], reply] }, ctx);
	await ext.fire("agent_settled", { aborted: false }, ctx);

	assert.equal(appended.length, 1);
	const [[type, data]] = appended;
	const render = ext.pi.entryRenderers[type];
	const summary = render({ data }, { expanded: false }, theme);
	assert.match(lines(summary)[0], /^\u25b8 2 tools \u00b7 \d+s$/);
	assert.equal(lines(summary, 12).length, 1);
	assert.match(lines(render({ data }, { expanded: true }, theme))[0], /^\u25be 2 tools/);
	assert.deepEqual(lines(render({ data }, { expanded: true }, theme)).slice(1), ["  bash, read"]);
	const transform = ext.pi.markdownTransformer as (text: string, context: { messageType: string }) => string;
	const think = () => transform("pondering", { messageType: "assistant-thinking" });
	assert.equal(think(), "");
	summary.handleMouse({ type: "click", button: "left", x: 0, y: 0 });
	assert.equal(ui.expanded, false);
	assert.equal(think(), "pondering");
	assert.match(lines(summary)[0], /^\u25be 2 tools/);
	assert.deepEqual(lines(summary).slice(1), ["  bash, read"]);
	summary.handleMouse({ type: "click", button: "left", x: 0, y: 0 });
	assert.equal(think(), "");
	assert.deepEqual(lines(summary).map((line: string) => line[0]), ["\u25b8"]);
});

test("the summary line shows the turn's token count from assistant usage, and old entries without it are unchanged", async () => {
	const { ext, ctx, appended } = await load();
	await ext.fire("session_start", {}, ctx);
	await ext.fire("agent_start", {}, ctx);
	const usage = (u: object) => ({ ...messages[1], usage: u });
	await ext.fire("agent_end", { messages: [usage({ totalTokens: 9000 }), usage({ input: 1000, output: 500, cacheRead: 1000, cacheWrite: 500 }), messages[2]] }, ctx);
	await ext.fire("agent_settled", { aborted: false }, ctx);
	const [[type, data]] = appended;
	const render = ext.pi.entryRenderers[type];
	assert.match(lines(render({ data }, { expanded: false }, theme))[0], /^\u25b8 1 tool \u00b7 \d+s \u00b7 12k tokens$/);
	assert.doesNotMatch(lines(render({ data }, { expanded: true }, theme))[0], /tokens/);
	for (const tokens of [undefined, 0]) {
		assert.match(lines(render({ data: { ...data, tokens } }, { expanded: false }, theme))[0], /^\u25b8 1 tool \u00b7 \d+s$/);
	}
});

test("thinking text is blanked and other surfaces are left alone", async () => {
	const { ext, ui, ctx } = await load();
	await ext.fire("session_start", {}, ctx);
	const transform = ext.pi.markdownTransformer as (text: string, context: { messageType: string }) => string;
	assert.deepEqual((ext.pi.markdownTransformerOptions as any).messageTypes, ["assistant", "assistant-thinking"]);
	assert.equal(transform("pondering", { messageType: "assistant-thinking" }), "");
	ui.expanded = true;
	assert.equal(transform("pondering", { messageType: "assistant-thinking" }), "pondering");
});

test("a turn with no tools gets no summary line", async () => {
	const { ext, ctx, appended } = await load();
	await ext.fire("agent_start", {}, ctx);
	await ext.fire("agent_end", { messages: [messages[0], messages[4]] }, ctx);
	await ext.fire("agent_settled", { aborted: false }, ctx);
	assert.deepEqual(appended, []);
});

test("tool rows hide their result while collapsed, and hide whole once their turn settles until expanded, except failed ones", async () => {
	const { ext, ui, ctx } = await load();
	const base = { renderCall: () => ({ render: () => ["bash ls"] }), renderResult: () => ({ render: () => ["full output"] }) };
	const row = (id: string, isError = false) => {
		const renderers = ext.pi.toolRenderers[0]("bash", () => base);
		const context = { toolCallId: id, isError, isPartial: false, expanded: ui.expanded, invalidate: () => {} };
		const result = { content: [{ type: "text", text: "full output" }] };
		const call = renderers.renderCall({}, theme, context).render(80);
		return { shell: renderers.renderShell ?? "default", call, result: renderers.renderResult(result, { expanded: ui.expanded }, theme, context).render(80) };
	};
	await ext.fire("session_start", {}, ctx);
	assert.deepEqual(row("1"), { shell: "default", call: ["bash ls"], result: [] });
	await ext.fire("agent_start", {}, ctx);
	await ext.fire("agent_end", { messages }, ctx);
	await ext.fire("agent_settled", { aborted: false }, ctx);
	assert.deepEqual(row("1"), { shell: "self", call: [], result: [] });
	assert.deepEqual(row("2", true), { shell: "default", call: ["bash ls"], result: ["full output"] });
	ui.expanded = true;
	assert.deepEqual(row("1"), { shell: "default", call: ["bash ls"], result: ["full output"] });
});

test("text the agent writes before a tool call is hidden until a turn opens, and its final reply stays shown", async () => {
	const { ext, ui, ctx } = await load();
	const early = { role: "assistant", content: [{ type: "text", text: "Loaded earlier." }, { type: "toolCall", id: "8", name: "bash", arguments: {} }] };
	await ext.fire("session_start", {}, { ...ctx, sessionManager: { ...ctx.sessionManager, getBranch: () => [{ type: "message", message: early }] } } as any);
	const step = { role: "assistant", content: [{ type: "text", text: "Checking the logs." }, { type: "toolCall", id: "1", name: "bash", arguments: {} }] };
	await ext.fire("message_end", { message: step }, ctx);
	await ext.fire("message_end", { message: messages[4] }, ctx);
	const transform = ext.pi.markdownTransformer as (text: string, context: { messageType: string }) => string;
	const show = (text: string) => transform(text, { messageType: "assistant" });
	assert.deepEqual([show("Loaded earlier."), show("Checking the logs."), show("Fixed the bug.\nMore detail here.")], ["", "", "Fixed the bug.\nMore detail here."]);
	ui.expanded = true;
	assert.equal(show("Checking the logs."), "Checking the logs.");
});

test("rows of turns summarised in the loaded session start hidden", async () => {
	const { ext, ctx } = await load();
	const branch = [{ type: "custom", customType: "collapse-turns", data: { tools: ["bash"], toolCallIds: ["9"], ms: 0 } }];
	await ext.fire("session_start", {}, { ...ctx, sessionManager: { ...ctx.sessionManager, getBranch: () => branch } } as any);
	const renderers = ext.pi.toolRenderers[0]("bash", () => ({}));
	assert.deepEqual(renderers.renderCall({}, theme, { toolCallId: "9", isError: false, invalidate: () => {} }).render(80), []);
	assert.equal(renderers.renderShell, "self");
});

test("does nothing unless the setting is on", async () => {
	const ext = await loadExtension("collapse-turns/index", { agentDir: forksAgentDir() });
	await ext.fire("agent_start");
	await ext.fire("agent_end", { messages });
	await ext.fire("agent_settled", { aborted: false });
	assert.deepEqual(ext.pi.appended, []);
	assert.deepEqual(ext.pi.toolRenderers, []);
});

test("a thinking label set by another extension after session start is cleared again when the agent starts", async () => {
	const { ext, ui, ctx } = await load();
	await ext.fire("session_start", {}, ctx);
	ui.setHiddenThinkingLabel("Thinking...");
	await ext.fire("agent_start", {}, ctx);
	assert.equal(ui.hiddenThinkingLabel, "");
});

test("session start tells pi-compact-tools to leave thinking to this extension, turns custom tools compact again, and keeps its other settings", async () => {
	const dir = forksAgentDir({ collapseTurns: true });
	writeFileSync(join(dir, "compact-tools.json"), JSON.stringify({ style: "claude", custom_tools: { auto_compact: false, enabled: false } }));
	const ext = await loadExtension("collapse-turns/index", { agentDir: dir });
	await ext.fire("session_start", {}, ext.makeCtx({ ui: { ...ext.ctx.ui, setHiddenThinkingLabel() {}, getToolsExpanded: () => false } }));
	assert.deepEqual(JSON.parse(readFileSync(join(dir, "compact-tools.json"), "utf8")), {
		style: "claude",
		thinking: false,
		custom_tools: { auto_compact: false },
	});
});
