// Shows each finished agent turn as a one-line summary (tool count, duration, the reply's first line) that lists the turn's tools when expanded, and shows each tool row as only its call line until expanded. Ctrl+O expands both. Failed tool results stay shown.
// Config: pi-context/forks.json in the pi agent directory, written by llm-prompts install: `collapseTurns` from `collapse_turns` under `[pi]` in config.toml (default false, which turns this extension off).
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { Text, truncateToWidth } from "@earendil-works/pi-tui";
import { installedOr } from "../pi-context/installed.ts";

const ENTRY_TYPE = "collapse-turns";

type Summary = { tools: string[]; ms: number; reply: string };
type Block = { type: string; text?: string };
type Message = { role: string; toolName?: string; content?: Block[] | string };

const textOf = (content: Message["content"]) =>
	typeof content === "string" ? content : (content ?? []).flatMap((block) => (block.type === "text" && block.text ? [block.text] : [])).join("\n");

function summarise(messages: Message[], ms: number): Summary {
	const tools = messages.flatMap((message) => (message.role === "toolResult" && message.toolName ? [message.toolName] : []));
	const reply = [...messages].reverse().find((message) => message.role === "assistant" && textOf(message.content).trim());
	return { tools, ms, reply: reply ? (textOf(reply.content).trim().split("\n")[0] ?? "") : "" };
}

export default function (pi: ExtensionAPI) {
	if (!installedOr("collapseTurns", false)) return;
	let started = Date.now();

	pi.registerToolRenderer((_toolName, next) => {
		const base = next();
		return {
			...base,
			renderResult(result, options, theme, context) {
				if (!options.expanded && !context.isError) return new Text("", 0, 0);
				return base?.renderResult?.(result, options, theme, context) ?? new Text(theme.fg("toolOutput", textOf(result.content as Block[])), 0, 0);
			},
		};
	});

	pi.registerEntryRenderer<Summary>(ENTRY_TYPE, (entry, { expanded }, theme) => {
		const { tools, ms, reply } = entry.data ?? { tools: [], ms: 0, reply: "" };
		const head = [`\u25b8 ${tools.length} tool${tools.length === 1 ? "" : "s"}`, `${Math.round(ms / 1000)}s`, ...(reply ? [reply] : [])].join(" \u00b7 ");
		const lines = [theme.fg("dim", head), ...(expanded && tools.length ? [theme.fg("dim", `  ${tools.join(", ")}`)] : [])];
		return { render: (width: number) => lines.map((line) => truncateToWidth(line, width)), invalidate: () => {} };
	});

	pi.on("agent_start", () => {
		started = Date.now();
	});

	pi.on("agent_end", (event) => {
		pi.appendEntry<Summary>(ENTRY_TYPE, summarise(event.messages as Message[], Date.now() - started));
	});
}
