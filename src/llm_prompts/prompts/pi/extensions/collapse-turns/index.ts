// Adds a one-line summary when the agent settles after using tools (tool count, duration, and the tool names when expanded) and hides the settled turn's tool rows, thinking text and the hidden-thinking label. Running tool rows show only their call line. Ctrl+O expands them all. A click on a summary line in fullscreen mode opens only that turn's tool rows, and shows thinking while any turn is open. Failed tool rows stay shown.
// Config: pi-context/forks.json in the pi agent directory, written by llm-prompts install: `collapseTurns` from `collapse_turns` under `[pi]` in config.toml (default false, which turns this extension off).
import type { ExtensionAPI, ExtensionContext, SessionEntry, Theme, ToolRenderers } from "@earendil-works/pi-coding-agent";
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { getAgentDir } from "@earendil-works/pi-coding-agent";
import { MouseRegion, Text, truncateToWidth } from "@earendil-works/pi-tui";
import { installedOr } from "../pi-context/installed.ts";

const ENTRY_TYPE = "collapse-turns";

type Summary = { tools: string[]; toolCallIds?: string[]; ms: number };
type Block = { type: string; text?: string };
type ToolRenderContext = Parameters<NonNullable<ToolRenderers["renderCall"]>>[2];
type Message = { role: string; toolName?: string; toolCallId?: string; content?: Block[] | string };

const textOf = (content: Message["content"]) =>
	typeof content === "string" ? content : (content ?? []).flatMap((block) => (block.type === "text" && block.text ? [block.text] : [])).join("\n");

function summarise(messages: Message[], ms: number): Summary {
	const results = messages.filter((message) => message.role === "toolResult" && message.toolName);
	return {
		tools: results.map((message) => message.toolName ?? ""),
		toolCallIds: results.flatMap((message) => (message.toolCallId ? [message.toolCallId] : [])),
		ms,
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

function summaryLines(tools: string[], ms: number, isOpen: boolean, theme: Theme): string[] {
	const head = [`\u25b8 ${tools.length} tool${tools.length === 1 ? "" : "s"}`, `${Math.round(ms / 1000)}s`].join(" \u00b7 ");
	return [theme.fg("dim", head), ...(isOpen && tools.length ? [theme.fg("dim", `  ${tools.join(", ")}`)] : [])];
}

function settledIds(branch: SessionEntry[]): string[] {
	return branch.flatMap((entry) => (entry.type === "custom" && entry.customType === ENTRY_TYPE ? ((entry.data as Summary).toolCallIds ?? []) : []));
}

// pi-compact-tools restyles thinking and replaces the rows of tools whose renderer is not pi's own, which undoes the hiding here.
// Turn both off in its config so this extension owns them, and keep every other setting.
function leaveRowsToCollapseTurns(): void {
	const file = join(getAgentDir(), "compact-tools.json");
	try {
		const config = existsSync(file) ? JSON.parse(readFileSync(file, "utf8")) : {};
		const custom = typeof config.custom_tools === "object" && config.custom_tools ? config.custom_tools : {};
		if (config.thinking === false && custom.enabled === false) return;
		writeFileSync(file, `${JSON.stringify({ ...config, thinking: false, custom_tools: { ...custom, enabled: false } }, null, 2)}\n`);
	} catch {
		// An unreadable config is left alone.
	}
}

export default function (pi: ExtensionAPI) {
	if (!installedOr("collapseTurns", false)) return;
	let started: number | undefined;
	let runMessages: Message[] = [];
	let ui: ExtensionContext["ui"] | undefined;
	const settled = new Set<string>();
	const open = new Set<string>();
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
		const { tools, ms, toolCallIds = [] } = entry.data ?? { tools: [], ms: 0 };
		const isOpen = expanded || toolCallIds.some((id) => open.has(id));
		const lines = summaryLines(tools, ms, isOpen, theme);
		return new MouseRegion({ render: (width: number) => lines.map((line) => truncateToWidth(line, width)), invalidate: () => {} }, (event) => {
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
		leaveRowsToCollapseTurns();
		pi.registerMarkdownTransformer((markdown) => (open.size || ui?.getToolsExpanded() ? markdown : ""), { messageTypes: ["assistant-thinking"] });
		settledIds(ctx.sessionManager.getBranch()).forEach((id) => void settled.add(id));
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
