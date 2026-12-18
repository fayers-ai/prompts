import assert from "node:assert/strict";
import { test } from "vitest";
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

const end = (ext: any, ctx: any, ...list: object[]) => list.reduce((p: Promise<unknown>, message) => p.then(() => ext.fire("message_end", { message }, ctx)), Promise.resolve());
const rowOf = (ext: any, ui: any, id: string, isError = false) => {
	const base = { renderCall: () => ({ render: () => ["bash ls"] }), renderResult: () => ({ render: () => ["full output"] }) };
	const renderers = ext.pi.toolRenderers[0]("bash", () => base);
	const context = { toolCallId: id, isError, isPartial: false, expanded: ui.expanded, invalidate: () => {} };
	return renderers.renderCall({}, theme, context);
};

test("tool rows fold into one summary above them when the next message appears, and a click opens only that run, with thinking", async () => {
	const { ext, ui, ctx, appended } = await load();
	await ext.fire("session_start", {}, ctx);
	assert.equal(ui.hiddenThinkingLabel, "");
	await ext.fire("agent_start", {}, ctx);
	await end(ext, ctx, messages[0], messages[1], messages[2], messages[3]);
	assert.equal(appended.length, 0);
	assert.deepEqual(lines(rowOf(ext, ui, "1")), ["bash ls"]);
	await end(ext, ctx, messages[4]);
	assert.equal(appended.length, 1);
	const [[, data]] = appended;
	assert.deepEqual(data.toolCallIds, ["1", "2"]);
	const first = rowOf(ext, ui, "1");
	assert.match(lines(first)[0], /^\u25b8 2 tools \u00b7 \d+s$/);
	assert.equal(lines(first).length, 1);
	assert.deepEqual(lines(rowOf(ext, ui, "2")), []);
	assert.deepEqual(lines(ext.pi.entryRenderers["collapse-turns"]({ data }, { expanded: false }, theme)), []);
	const transform = ext.pi.markdownTransformer as (text: string, context: { messageType: string }) => string;
	const think = () => transform("pondering", { messageType: "assistant-thinking" });
	assert.equal(think(), "");
	first.handleMouse({ type: "click", button: "left", x: 0, y: 0 });
	assert.equal(think(), "pondering");
	const openRow = rowOf(ext, ui, "1");
	const open = lines(openRow);
	assert.match(open[0], /^\u25be 2 tools/);
	assert.deepEqual(open.slice(1, 2), ["  bash, read"]);
	assert.equal(open[2], "bash ls");
	const click = (y: number) => openRow.handleMouse?.({ type: "click", button: "left", x: 0, y, width: 80, height: open.length });
	assert.equal(click(2), undefined);
	assert.ok(click(0));
	assert.equal(think(), "");
	assert.deepEqual(lines(rowOf(ext, ui, "2")), []);
});

test("a user message also folds the rows before it, and the leftover run folds when the agent settles", async () => {
	const { ext, ctx, appended } = await load();
	await ext.fire("agent_start", {}, ctx);
	await end(ext, ctx, messages[1], messages[2], { role: "user", content: "next" });
	assert.equal(appended.length, 1);
	await end(ext, ctx, messages[1], { ...messages[3], toolCallId: "5" });
	assert.equal(appended.length, 1);
	await ext.fire("agent_settled", { aborted: false }, ctx);
	assert.equal(appended.length, 2);
});

test("the summary line shows context growth over the folded calls, and old entries without it are unchanged", async () => {
	const { ext, ui, ctx, appended } = await load();
	await ext.fire("session_start", {}, ctx);
	await ext.fire("agent_start", {}, ctx);
	const call = (usage: object, id: string) => ({ role: "assistant", content: [{ type: "toolCall", id, name: "bash", arguments: {} }], usage });
	await end(ext, ctx, call({ totalTokens: 100000 }, "0"), messages[2], call({ totalTokens: 109000 }, "1"), call({ totalTokens: 112000 }, "2"), messages[3], messages[4]);
	assert.equal(appended[0][1].growth, 12000);
	assert.match(lines(rowOf(ext, ui, "1"))[0], /^\u25b8 2 tools \u00b7 \d+s \u00b7 \+12k ctx$/);
	ui.expanded = true;
	assert.doesNotMatch(lines(rowOf(ext, ui, "1"))[0], /ctx/);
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
	await end(ext, ctx, messages[0], messages[4]);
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
	await end(ext, ctx, ...messages);
	assert.deepEqual(row("1").result, []);
	assert.equal(row("1").shell, "self");
	assert.equal(row("2").call.length, 0);
	assert.deepEqual(row("2", true), { shell: "default", call: ["bash ls"], result: ["full output"] });
	ui.expanded = true;
	assert.deepEqual(row("1"), { shell: "default", call: ["\u25be 2 tools \u00b7 0s", "  bash, read", "bash ls"], result: ["full output"] });
});

test("text the agent writes before a tool call stays shown until the turn's summary exists, then hides until a turn opens, and its final reply stays shown", async () => {
	const { ext, ui, ctx } = await load();
	const early = { role: "assistant", content: [{ type: "text", text: "Loaded earlier." }, { type: "toolCall", id: "8", name: "bash", arguments: {} }] };
	const branch = [{ type: "message", message: early }, { type: "custom", customType: "collapse-turns", data: { tools: ["bash"], toolCallIds: ["8"], ms: 0 } }];
	await ext.fire("session_start", {}, { ...ctx, sessionManager: { ...ctx.sessionManager, getBranch: () => branch } } as any);
	const step = { role: "assistant", content: [{ type: "text", text: "Checking the logs." }, { type: "toolCall", id: "1", name: "bash", arguments: {} }] };
	const transform = ext.pi.markdownTransformer as (text: string, context: { messageType: string }) => string;
	const show = (text: string) => transform(text, { messageType: "assistant" });
	await ext.fire("message_end", { message: step }, ctx);
	assert.deepEqual([show("Loaded earlier."), show("Checking the logs.")], ["", "Checking the logs."]);
	await ext.fire("message_end", { message: messages[2] }, ctx);
	assert.equal(show("Checking the logs."), "Checking the logs.");
	await ext.fire("message_end", { message: messages[4] }, ctx);
	assert.deepEqual([show("Loaded earlier."), show("Checking the logs."), show("Fixed the bug.\nMore detail here.")], ["", "", "Fixed the bug.\nMore detail here."]);
	ui.expanded = true;
	assert.equal(show("Checking the logs."), "Checking the logs.");
});

test("rows of turns summarised in the loaded session start hidden", async () => {
	const { ext, ctx } = await load();
	const branch = [{ type: "custom", customType: "collapse-turns", data: { tools: ["bash"], toolCallIds: ["9"], ms: 0 } }];
	await ext.fire("session_start", {}, { ...ctx, sessionManager: { ...ctx.sessionManager, getBranch: () => branch } } as any);
	const renderers = ext.pi.toolRenderers[0]("bash", () => ({}));
	assert.match(renderers.renderCall({}, theme, { toolCallId: "9", isError: false, invalidate: () => {} }).render(80)[0], /1 tool/);
	assert.equal(renderers.renderShell, "self");
});

test("does nothing unless the setting is on", async () => {
	const ext = await loadExtension("collapse-turns/index", { agentDir: forksAgentDir() });
	await ext.fire("agent_start");
	await ext.fire("message_end", { message: messages[2] });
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

test("the base renderer never receives a component collapse-turns created", async () => {
	const { ext, ui, ctx } = await load();
	const seen: unknown[] = [];
	const own = new Set<unknown>();
	const make = (line: string, c: any) => (seen.push(c.lastComponent), own.add({ render: () => [line] }), [...own].pop());
	const base = {
		renderCall: (_a: unknown, _t: unknown, c: any) => make("bash ls", c),
		renderResult: (_r: unknown, _o: unknown, _t: unknown, c: any) => make("full output", c),
	};
	const renderers = ext.pi.toolRenderers[0]("bash", () => base);
	let last: any;
	const draw = () => {
		const context = { toolCallId: "1", isError: false, isPartial: false, expanded: ui.expanded, invalidate: () => {}, lastComponent: last };
		renderers.renderCall({}, theme, context);
		last = renderers.renderResult({ content: [{ type: "text", text: "full output" }] }, { expanded: ui.expanded }, theme, context);
		return last.render(80);
	};
	await ext.fire("session_start", {}, ctx);
	await ext.fire("agent_start", {}, ctx);
	await end(ext, ctx, ...messages);
	assert.deepEqual(draw(), []);
	ui.expanded = true;
	assert.deepEqual(draw(), ["full output"]);
	ui.expanded = false;
	assert.deepEqual(draw(), []);
	ui.expanded = true;
	draw();
	assert.ok(seen.every((component) => component === undefined || own.has(component)));
});
