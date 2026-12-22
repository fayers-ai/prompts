// Folds the tool rows between two messages into a one-line summary drawn above them (tool count, duration, context growth, and the tool names when expanded) once the next message appears, and hides those tool rows, thinking text, text written before a tool call (once its summary line is drawn) and the hidden-thinking label. Running tool rows show only their call line. Ctrl+O expands them all. A click on a summary line in fullscreen mode opens only that turn's tool rows, and shows thinking while any turn is open. Failed tool rows stay shown. An assistant message that would draw only blank lines (its text emptied by a transformer after pi added the leading blank line) draws nothing.
// Config: pi-context/forks.json in the pi agent directory, written by fai-prompts install: `collapseTurns` from `collapse_turns` under `[output]` in config.toml (default false, which turns this extension off).
import { branchOf } from "../pi-context/branch.ts";
import type { ExtensionAPI, ExtensionContext, SessionEntry, Theme, ToolRenderers } from "@earendil-works/pi-coding-agent";
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { AssistantMessageComponent, getAgentDir } from "@earendil-works/pi-coding-agent";
import { Container, MouseRegion, Text, truncateToWidth, visibleWidth, type Component } from "@earendil-works/pi-tui";
import { formatTokens } from "../core/status.js";
import { usageTokens } from "../pi-context/tokens.ts";
import { installedSetting } from "../pi-context/installed.ts";

const ENTRY_TYPE = "collapse-turns";

type Summary = { tools: string[]; toolCallIds?: string[]; ms: number; growth?: number };
type Block = { type: string; text?: string; id?: string };
type ToolRenderContext = Parameters<NonNullable<ToolRenderers["renderCall"]>>[2];
type Message = { role: string; toolName?: string; toolCallId?: string; content?: Block[] | string; usage?: Usage };
type Usage = { totalTokens?: number; input?: number; output?: number; cacheRead?: number; cacheWrite?: number };

const tokensOf = (usage: Usage | undefined) => (usage ? usageTokens(usage) : 0);

const textOf = (content: Message["content"]) =>
	typeof content === "string" ? content : (content ?? []).flatMap((block) => (block.type === "text" && block.text ? [block.text] : [])).join("\n");

// The context size after the last call in the run minus the size before the first. `before` is the context size of the call that came before the run.
function summarise(messages: Message[], ms: number, before?: number): Summary {
	const results = messages.filter((message) => message.role === "toolResult" && message.toolName);
	const sizes = messages.flatMap((message) => (message.role === "assistant" && message.usage ? [tokensOf(message.usage)] : []));
	const base = before ?? sizes[0];
	return {
		tools: results.map((message) => message.toolName ?? ""),
		toolCallIds: results.flatMap((message) => (message.toolCallId ? [message.toolCallId] : [])),
		ms,
		growth: base === undefined || !sizes.length ? undefined : sizes[sizes.length - 1] - base,
	};
}

const empty = () => new Text("", 0, 0);

function collapsibleRenderers(base: ToolRenderers | undefined, isHidden: (id: string) => boolean, isOpen: (id: string) => boolean, onTrack: (context: ToolRenderContext) => void, summaryOf: (id: string, theme: Theme) => Component | undefined): ToolRenderers {
	let row: { id: string; isError: boolean } | undefined;
	// The base renderer reuses its last component, so it only gets back one it made.
	const made: { call?: Component; result?: Component } = {};
	const asBase = (context: ToolRenderContext, kind: "call" | "result"): ToolRenderContext => ({ ...context, lastComponent: made[kind] });
	const hidden = () => !!row && !row.isError && isHidden(row.id);
	const track = (context: ToolRenderContext) => {
		const first = !row;
		row = { id: context.toolCallId, isError: context.isError };
		onTrack(context);
		if (first && hidden()) queueMicrotask(context.invalidate);
		return hidden();
	};
	return {
		...base,
		get renderShell() {
			return hidden() ? "self" : base?.renderShell;
		},
		renderCall(args, theme, context) {
			const hide = track(context);
			const summary = summaryOf(context.toolCallId, theme);
			if (hide) return summary ?? empty();
			// pi draws its default call line when renderCall throws.
			if (!base?.renderCall) throw new Error("no call renderer");
			const call = base.renderCall(args, theme, asBase(context, "call"));
			made.call = call;
			if (!summary) return call;
			// A container routes a click on the summary line to the summary, which toggles the whole run.
			const row = new Container();
			row.addChild(summary);
			row.addChild(call);
			return row;
		},
		renderResult(result, options, theme, context) {
			if (track(context) || (!options.expanded && !isOpen(context.toolCallId) && !context.isError)) return empty();
			const drawn = base?.renderResult?.(result, options, theme, asBase(context, "result"));
			made.result = drawn;
			return drawn ?? new Text(theme.fg("toolOutput", textOf(result.content as Block[])), 0, 0);
		},
	};
}

function summaryLines(tools: string[], ms: number, growth: number | undefined, isOpen: boolean, theme: Theme): string[] {
	const head = [`${isOpen ? "\u25be" : "\u25b8"} ${tools.length} tool${tools.length === 1 ? "" : "s"}`, `${Math.round(ms / 1000)}s`, ...(!isOpen && growth ? [`${growth < 0 ? "-" : "+"}${formatTokens(Math.abs(growth))} ctx`] : [])].join(" \u00b7 ");
	return [theme.fg("dim", head), ...(isOpen && tools.length ? [theme.fg("dim", `  ${tools.join(", ")}`)] : [])];
}

const stepTexts = (message: Message | undefined): { text: string; ids: string[] }[] => {
	if (message?.role !== "assistant" || !Array.isArray(message.content)) return [];
	const ids = message.content.flatMap((block) => (block.type === "toolCall" && block.id ? [block.id] : []));
	return ids.length ? message.content.flatMap((block) => (block.type === "text" && block.text?.trim() ? [{ text: block.text.trim(), ids }] : [])) : [];
};

// Hides thinking, and the text of tool-calling assistant messages once the summary of their tool calls exists, while no turn is open. The returned function loads that text from a branch.
function hideTurnText(pi: ExtensionAPI, anyOpen: () => boolean, settled: Set<string>): (branch: readonly SessionEntry[]) => void {
	const steps = new Map<string, string[]>();
	const addStep = (message: Message | undefined) => stepTexts(message).forEach(({ text, ids }) => void steps.set(text, ids));
	const folded = (text: string) => steps.get(text)?.every((id) => settled.has(id)) ?? false;
	pi.on("message_end", (event) => addStep(event.message as Message));
	return (branch) => {
		pi.registerMarkdownTransformer(
			(markdown, { messageType }) => (anyOpen() || (messageType === "assistant" && !folded(markdown.trim())) ? markdown : ""),
			{ messageTypes: ["assistant", "assistant-thinking"] },
		);
		for (const entry of branch) if (entry.type === "message") addStep(entry.message as Message);
	};
}

// pi-compact-tools restyles thinking, which undoes the hiding here.
// Turn that off in its config so this extension owns it, and keep every other setting.
// Drop `custom_tools.enabled: false`, so custom tools render compact.
function leaveThinkingToCollapseTurns(): void {
	const file = join(getAgentDir(), "compact-tools.json");
	try {
		const config = existsSync(file) ? JSON.parse(readFileSync(file, "utf8")) : {};
		const { enabled, ...custom } = config.custom_tools ?? {};
		if (config.thinking === false && enabled !== false) return;
		const next = { ...config, thinking: false, ...(enabled === false && { custom_tools: custom }) };
		writeFileSync(file, `${JSON.stringify(next, null, 2)}\n`);
	} catch {
		// An unreadable config is left alone.
	}
}

// Gathers the messages of each run of tool calls and stores a summary entry once a user message or an assistant message with no tool call follows, or the agent settles.
function foldOnMessages(pi: ExtensionAPI, getUi: () => ExtensionContext["ui"] | undefined, onSummary: (summary: Summary) => void): void {
	let started = Date.now();
	let group: Message[] = [];
	let lastContext: number | undefined;
	let contextBefore: number | undefined;
	const fold = () => {
		const summary = summarise(group, Date.now() - started, contextBefore);
		group = [];
		started = Date.now();
		if (!summary.tools.length) return;
		pi.appendEntry<Summary>(ENTRY_TYPE, summary);
		onSummary(summary);
	};
	pi.on("agent_start", () => {
		started = Date.now();
		getUi()?.setHiddenThinkingLabel("");
	});
	pi.on("message_end", (event) => {
		const message = event.message as Message;
		const calls = message.role === "assistant" && Array.isArray(message.content) && message.content.some((block) => block.type === "toolCall");
		if (message.role === "user" || (message.role === "assistant" && !calls)) fold();
		if (!group.length) contextBefore = lastContext;
		if (message.role === "assistant" || message.role === "toolResult") group.push(message);
		if (message.role === "assistant" && message.usage) lastContext = tokensOf(message.usage);
	});
	pi.on("agent_settled", fold);
}

function summaryComponent(summary: Summary | undefined, theme: Theme, allExpanded: () => boolean, open: Set<string>, invalidators: Map<string, () => void>): Component | undefined {
	const { tools, ms, growth, toolCallIds = [] } = summary ?? { tools: [], ms: 0 };
	if (!toolCallIds.length) return undefined;
	const render = (width: number) => summaryLines(tools, ms, growth, allExpanded() || toolCallIds.some((each) => open.has(each)), theme).map((line) => truncateToWidth(line, width));
	return new MouseRegion({ render, invalidate: () => {} }, (event) => {
		if (event.type !== "click" || event.button !== "left") return undefined;
		for (const each of toolCallIds) {
			if (!open.delete(each)) open.add(each);
			invalidators.get(each)?.();
		}
		return { handled: true };
	});
}

const HIDE_BLANK = Symbol.for("llm-prompts.hide-blank-assistant-messages");

/** Makes an assistant message that would draw only blank lines draw none. Pi adds a leading blank line before a text block whose raw text is non-empty, so a turn whose text a transformer empties leaves a gap. */
function hideBlankAssistantMessages(): void {
	const proto = AssistantMessageComponent?.prototype as unknown as { render?: (width: number) => string[]; [HIDE_BLANK]?: true } | undefined;
	const original = proto?.render;
	if (!proto || proto[HIDE_BLANK] || typeof original !== "function") return;
	proto[HIDE_BLANK] = true;
	proto.render = function (this: unknown, width: number) {
		const rendered = original.call(this, width);
		return rendered.every((line) => visibleWidth(line) === 0) ? [] : rendered;
	};
}

export default function (pi: ExtensionAPI) {
	if (!installedSetting("collapseTurns")) return;
	hideBlankAssistantMessages();
	let ui: ExtensionContext["ui"] | undefined;
	const [settled, open] = [new Set<string>(), new Set<string>()];
	const summaries = new Map<string, Summary>();
	const loadTurnText = hideTurnText(pi, () => open.size > 0 || !!ui?.getToolsExpanded(), settled);
	const invalidators = new Map<string, () => void>();

	const addSummary = (summary: Summary) => {
		const ids = summary.toolCallIds ?? [];
		if (ids.length) summaries.set(ids[0], summary);
		ids.forEach((id) => void settled.add(id));
	};

	// The summary is drawn above the first row of its run, as an entry would land after the rows.
	const summaryOf = (id: string, theme: Theme) => summaryComponent(summaries.get(id), theme, () => !!ui?.getToolsExpanded(), open, invalidators);

	pi.registerToolRenderer((_toolName, next) =>
		collapsibleRenderers(
			next(),
			(id) => settled.has(id) && !open.has(id) && ui?.getToolsExpanded() === false,
			(id) => open.has(id),
			(context) => invalidators.set(context.toolCallId, context.invalidate),
			summaryOf,
		),
	);

	// The summary is drawn by the first tool row, so the entry only stores it.
	pi.registerEntryRenderer<Summary>(ENTRY_TYPE, () => empty());

	pi.on("session_start", (_event, ctx) => {
		ui = ctx.ui;
		ui.setHiddenThinkingLabel("");
		leaveThinkingToCollapseTurns();
		const branch = branchOf(ctx.sessionManager);
		loadTurnText(branch);
		for (const entry of branch) if (entry.type === "custom" && entry.customType === ENTRY_TYPE) addSummary(entry.data as Summary);
	});

	foldOnMessages(pi, () => ui, (summary) => {
		addSummary(summary);
		for (const id of summary.toolCallIds ?? []) invalidators.get(id)?.();
	});
}
