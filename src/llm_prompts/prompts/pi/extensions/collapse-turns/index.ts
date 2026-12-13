// Adds a one-line summary when the agent settles after using tools (tool count, duration, token count, and the tool names when expanded) and hides the settled turn's tool rows, thinking text, text written before a tool call and the hidden-thinking label. Running tool rows show only their call line. Ctrl+O expands them all. A click on a summary line in fullscreen mode opens only that turn's tool rows, and shows thinking while any turn is open. Failed tool rows stay shown.
// Config: pi-context/forks.json in the pi agent directory, written by llm-prompts install: `collapseTurns` from `collapse_turns` under `[pi]` in config.toml (default false, which turns this extension off).
import { branchOf } from "../pi-context/branch.ts";
import type { ExtensionAPI, ExtensionContext, SessionEntry, Theme, ToolRenderers } from "@earendil-works/pi-coding-agent";
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { getAgentDir } from "@earendil-works/pi-coding-agent";
import { MouseRegion, Text, truncateToWidth } from "@earendil-works/pi-tui";
import { formatTokens } from "../core/status.js";
import { usageTokens } from "../pi-context/tokens.ts";
import { installedSetting } from "../pi-context/installed.ts";

const ENTRY_TYPE = "collapse-turns";

type Summary = { tools: string[]; toolCallIds?: string[]; ms: number; tokens?: number };
type Block = { type: string; text?: string };
type ToolRenderContext = Parameters<NonNullable<ToolRenderers["renderCall"]>>[2];
type Message = { role: string; toolName?: string; toolCallId?: string; content?: Block[] | string; usage?: Usage };
type Usage = { totalTokens?: number; input?: number; output?: number; cacheRead?: number; cacheWrite?: number };

const tokensOf = (usage: Usage | undefined) => (usage ? usageTokens(usage) : 0);

const textOf = (content: Message["content"]) =>
	typeof content === "string" ? content : (content ?? []).flatMap((block) => (block.type === "text" && block.text ? [block.text] : [])).join("\n");

function summarise(messages: Message[], ms: number): Summary {
	const results = messages.filter((message) => message.role === "toolResult" && message.toolName);
	return {
		tools: results.map((message) => message.toolName ?? ""),
		toolCallIds: results.flatMap((message) => (message.toolCallId ? [message.toolCallId] : [])),
		ms,
		tokens: messages.reduce((sum, message) => sum + (message.role === "assistant" ? tokensOf(message.usage) : 0), 0),
	};
}

const empty = () => new Text("", 0, 0);

function collapsibleRenderers(base: ToolRenderers | undefined, isHidden: (id: string) => boolean, isOpen: (id: string) => boolean, onTrack: (context: ToolRenderContext) => void): ToolRenderers {
	let row: { id: string; isError: boolean } | undefined;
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
			if (track(context)) return empty();
			// pi draws its default call line when renderCall throws.
			if (!base?.renderCall) throw new Error("no call renderer");
			return base.renderCall(args, theme, context);
		},
		renderResult(result, options, theme, context) {
			if (track(context) || (!options.expanded && !isOpen(context.toolCallId) && !context.isError)) return empty();
			return base?.renderResult?.(result, options, theme, context) ?? new Text(theme.fg("toolOutput", textOf(result.content as Block[])), 0, 0);
		},
	};
}

function summaryLines(tools: string[], ms: number, tokens: number | undefined, isOpen: boolean, theme: Theme): string[] {
	const head = [`${isOpen ? "\u25be" : "\u25b8"} ${tools.length} tool${tools.length === 1 ? "" : "s"}`, `${Math.round(ms / 1000)}s`, ...(!isOpen && tokens ? [`${formatTokens(tokens)} tokens`] : [])].join(" \u00b7 ");
	return [theme.fg("dim", head), ...(isOpen && tools.length ? [theme.fg("dim", `  ${tools.join(", ")}`)] : [])];
}

const stepTexts = (message: Message | undefined) =>
	message?.role === "assistant" && Array.isArray(message.content) && message.content.some((block) => block.type === "toolCall")
		? message.content.flatMap((block) => (block.type === "text" && block.text?.trim() ? [block.text.trim()] : []))
		: [];

// Hides thinking and the text of tool-calling assistant messages while no turn is open. The returned function loads that text from a branch.
function hideTurnText(pi: ExtensionAPI, anyOpen: () => boolean): (branch: readonly SessionEntry[]) => void {
	const steps = new Set<string>();
	const addStep = (message: Message | undefined) => stepTexts(message).forEach((text) => void steps.add(text));
	pi.on("message_end", (event) => addStep(event.message as Message));
	return (branch) => {
		pi.registerMarkdownTransformer(
			(markdown, { messageType }) => (anyOpen() || (messageType === "assistant" && !steps.has(markdown.trim())) ? markdown : ""),
			{ messageTypes: ["assistant", "assistant-thinking"] },
		);
		for (const entry of branch) if (entry.type === "message") addStep(entry.message as Message);
	};
}

function settledIds(branch: readonly SessionEntry[]): string[] {
	return branch.flatMap((entry) => (entry.type === "custom" && entry.customType === ENTRY_TYPE ? ((entry.data as Summary).toolCallIds ?? []) : []));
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

export default function (pi: ExtensionAPI) {
	if (!installedSetting("collapseTurns")) return;
	let started: number | undefined;
	let runMessages: Message[] = [];
	let ui: ExtensionContext["ui"] | undefined;
	const [settled, open] = [new Set<string>(), new Set<string>()];
	const loadTurnText = hideTurnText(pi, () => open.size > 0 || !!ui?.getToolsExpanded());
	const invalidators = new Map<string, () => void>();

	pi.registerToolRenderer((_toolName, next) =>
		collapsibleRenderers(
			next(),
			(id) => settled.has(id) && !open.has(id) && ui?.getToolsExpanded() === false,
			(id) => open.has(id),
			(context) => invalidators.set(context.toolCallId, context.invalidate),
		),
	);

	pi.registerEntryRenderer<Summary>(ENTRY_TYPE, (entry, { expanded }, theme) => {
		const { tools, ms, tokens, toolCallIds = [] } = entry.data ?? { tools: [], ms: 0 };
		const render = (width: number) =>
			summaryLines(tools, ms, tokens, expanded || toolCallIds.some((id) => open.has(id)), theme).map((line) => truncateToWidth(line, width));
		return new MouseRegion({ render, invalidate: () => {} }, (event) => {
			if (event.type !== "click" || event.button !== "left" || !ui) return undefined;
			for (const id of toolCallIds) {
				if (!open.delete(id)) open.add(id);
				invalidators.get(id)?.();
			}
			return { handled: true };
		});
	});

	pi.on("session_start", (_event, ctx) => {
		ui = ctx.ui;
		ui.setHiddenThinkingLabel("");
		leaveThinkingToCollapseTurns();
		loadTurnText(branchOf(ctx.sessionManager));
		settledIds(branchOf(ctx.sessionManager)).forEach((id) => void settled.add(id));
	});

	pi.on("agent_start", () => {
		started ??= Date.now();
		ui?.setHiddenThinkingLabel("");
	});

	pi.on("agent_end", (event) => void runMessages.push(...(event.messages as Message[])));

	pi.on("agent_settled", (_event, ctx) => {
		ui = ctx.ui;
		const summary = summarise(runMessages, Date.now() - (started ?? Date.now()));
		[started, runMessages] = [undefined, []];
		if (!summary.tools.length) return;
		pi.appendEntry<Summary>(ENTRY_TYPE, summary);
		for (const id of summary.toolCallIds ?? []) {
			settled.add(id);
			invalidators.get(id)?.();
		}
	});
}
