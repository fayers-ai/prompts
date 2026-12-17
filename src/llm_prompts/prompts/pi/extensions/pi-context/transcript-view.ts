// Also exports the plain-text view of a fork's recent activity for the fork_list tool. Opens a picker of the background forks and an overlay with the picked fork's transcript, which follows its session file while the fork runs and streams the assistant message the file does not hold yet. Its input line sends the typed text to the fork as the user's steer, or as a new task for a finished fork, or to a team member's team for it to pass on, and tells the lead.
import fs from "node:fs";
import path from "node:path";
import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent";
import { Input, truncateToWidth, wrapTextWithAnsi } from "@earendil-works/pi-tui";
import { errorMessage, textOf } from "../core/value/index.js";
import { RESULTS_TYPE } from "./background.ts";
import { steerTarget } from "./fork.ts";
import { membersOf, type LiveView } from "./live-view.ts";
import { isLive, kindOf, registryOf, sessionFileOf, type Registry, type Run } from "./registry.ts";
import { sendOrHold } from "./pause/index.ts";

type Block = { type: string; text?: string; name?: string; arguments?: Record<string, unknown> };
type Message = { role?: string; content?: string | Block[]; toolName?: string; timestamp?: number };
type Entry = { type?: string; id?: string; message?: Message };
type Paint = { fg(color: string, text: string): string; bold(text: string): string };
/** Steers or continues fork `name` with `message` and returns the outcome line. */
export type Steer = (ctx: ExtensionContext, name: string, message: string) => Promise<string>;

const SHORTCUT = "ctrl+shift+o";
/** The tool result lines the view shows before it cuts the rest. */
const RESULT_LINES = 4;
const ARG_CHARS = 80;
/** How often the view checks for new transcript lines, often enough to show streamed text as it comes. */
const FOLLOW_MS = 250;
/** The terminal rows the overlay leaves free above and below it, besides its head, status and input lines. */
const MARGIN_ROWS = 4;
/** Marks a message the user typed in the fork view, so the fork knows the lead did not write it. */
const FROM_USER = "[from the user] ";

const flat = (text: string, max: number): string => {
	const line = text.replace(/\s+/g, " ").trim();
	return line.length > max ? `${line.slice(0, max - 3)}...` : line;
};
const messageText = (content: Message["content"]): string => (typeof content === "string" ? content : textOf(content ?? []));
const argOf = (args: Record<string, unknown> = {}): string => {
	const value = args.command ?? args.path ?? Object.values(args).find((arg) => typeof arg === "string");
	return typeof value === "string" ? `: ${flat(value, ARG_CHARS)}` : "";
};

/** The last entry a fork copied from the session it started from, as its handshake records it. */
const boundaryOf = (files: string): string | undefined => {
	try {
		const handshake = JSON.parse(fs.readFileSync(path.join(files, "handshake.json"), "utf8"));
		return handshake.inherited ?? handshake.billedFrom ?? undefined;
	} catch {
		return undefined;
	}
};

/** The fork's own session entries, without the history it copied from the lead or from a finished fork. */
const ownEntries = (file: string, boundary: string | undefined): Entry[] => {
	const entries = fs
		.readFileSync(file, "utf8")
		.split("\n")
		.flatMap((line) => {
			try {
				return line.trim() ? [JSON.parse(line) as Entry] : [];
			} catch {
				return [];
			}
		});
	const start = boundary ? entries.findIndex((entry) => entry.id === boundary) + 1 : 1;
	return entries.slice(Math.max(start, 1));
};

/** The session file of a fork, and a stamp that changes when the file does. */
const fileOf = (run: Run): { file?: string; stamp: string } => {
	const file = run.files && sessionFileOf(run.files, Boolean(run.model));
	const stat = file && fs.statSync(file, { throwIfNoEntry: false });
	return { file: stat ? file : undefined, stamp: stat ? `${file}:${stat.mtimeMs}:${stat.size}` : "" };
};

/** The lines of an assistant or tool result message. */
function replyLines(message: Message, paint: Paint): string[] {
	if (message.role === "assistant" && Array.isArray(message.content))
		return message.content.flatMap((block) => (block.type === "text" && block.text?.trim() ? block.text.trim().split("\n") : block.type === "toolCall" ? [paint.fg("muted", `\u2192 ${block.name}${argOf(block.arguments)}`)] : []));
	if (message.role !== "toolResult") return [];
	const lines = messageText(message.content).trimEnd().split("\n");
	const more = lines.length - RESULT_LINES;
	return [...lines.slice(0, RESULT_LINES), ...(more > 0 ? [`... ${more} more line${more === 1 ? "" : "s"}`] : [])].map((line) => paint.fg("dim", `  ${line}`));
}

/** A fork's transcript as lines: each prompt, marked `[received]` for a message after the first, the assistant's text and tool calls, and each tool result cut to its first lines. `pending` adds the messages a live fork streamed that its file does not hold yet. */
function transcriptLines(entries: Entry[] | undefined, pending: Message[], paint: Paint): string[] {
	const saved = new Set((entries ?? []).map(({ message }) => message?.timestamp).filter((stamp) => stamp !== undefined));
	const all = [...(entries ?? []), ...pending.filter(({ timestamp }) => timestamp === undefined || !saved.has(timestamp)).map((message) => ({ type: "message", message }))];
	if (!all.length) return [paint.fg("dim", "(no transcript yet)")];
	let prompted = false;
	return all.flatMap(({ type, message }): string[] => {
		if (type !== "message" || !message) return [];
		if (message.role === "user") {
			const mark = prompted ? "> [received] " : "> ";
			prompted = true;
			return messageText(message.content).split("\n").map((line, index) => paint.fg("accent", `${index ? "  " : mark}${line}`));
		}
		return replyLines(message, paint);
	});
}

/** The last `last` transcript lines of run `run`, then each steer it holds and has not received yet. */
export function forkActivity(run: Run, pending: Message[], last: number, paint: Paint = { fg: (_color, text) => text, bold: (text) => text }): string {
	const { file } = fileOf(run);
	const entries = file && run.files ? ownEntries(file, boundaryOf(run.files)) : undefined;
	const held = (run.held ?? []).map((message) => `[not received yet] ${flat(message, 200)}`);
	return [...transcriptLines(entries, isLive(run) ? pending : [], paint).slice(-last), ...held].join("\n");
}

/** The team that started each team member, by the member's run id. */
const teamsOf = (registry: Registry): Map<string, Run> => new Map(registry.all().flatMap((team) => (team.role === "team" && team.files ? membersOf(team.files).map((member) => [member.id, team] as const) : [])));
/** The forks and the members of each team, live ones first, then finished ones, newest first. */
const pickable = (registry: Registry): Run[] => [...registry.all(), ...registry.all().flatMap((run) => (run.role === "team" && run.files ? membersOf(run.files) : []))].sort((a, b) => Number(isLive(b)) - Number(isLive(a)) || b.startedAt - a.startedAt);

async function openForks(pi: ExtensionAPI, ctx: ExtensionContext, registry: Registry, steer: Steer, live?: Pick<LiveView, "pending">): Promise<void> {
	if (ctx.mode !== "tui") return;
	const runs = pickable(registry);
	if (!runs.length) return void ctx.ui.notify("No background forks yet.", "info");
	const labels = runs.map((run, index) => `${index + 1}. ${run.name} [${kindOf(run)}] ${run.state}`);
	const picked = runs[labels.indexOf((await ctx.ui.select("Background forks", labels)) ?? "")];
	if (!picked) return;
	const current = () => pickable(registry).find((run) => run.id === picked.id) ?? picked;
	const team = teamsOf(registry).get(picked.id);
	const target = team ?? picked;
	await ctx.ui.custom<void>(
		(tui, theme, keybindings, done) => {
			let stamp = "";
			let entries: Entry[] | undefined;
			let lines: string[] = [];
			let status = "";
			/** Whether the user's text reaches this run, or a member's team: not a stub or an older fork of the same name. */
			const steerable = () => steerTarget(registry, target.name)?.id === target.id;
			const input = new Input({ prompt: "> " });
			input.focused = true;
			input.onSubmit = (text) => {
				if (!text.trim()) return;
				input.setValue("");
				const name = team ? team.name : current().name;
				status = theme.fg("dim", "sending...");
				tui.requestRender();
				steer(ctx, name, `${FROM_USER}${team ? `for your member ${picked.name}: ` : ""}${text}`).then(
					(outcome) => {
						status = theme.fg("success", outcome);
						sendOrHold(pi, { customType: RESULTS_TYPE, content: `the user sent fork ${name}: ${JSON.stringify(text)}. ${outcome}`, display: true }, { deliverAs: "nextTurn" });
					},
					(error: unknown) => (status = theme.fg("error", `refused: ${errorMessage(error)}`)),
				).finally(() => tui.requestRender());
			};
			const refresh = () => {
				const run = current();
				const { file, stamp: next } = fileOf(run);
				if (next !== stamp) entries = file && run.files ? ownEntries(file, boundaryOf(run.files)) : undefined;
				stamp = next;
				const fresh = transcriptLines(entries, isLive(run) ? (live?.pending(run.id) ?? []) : [], theme);
				if (fresh.join("\n") === lines.join("\n")) return;
				lines = fresh;
				tui.requestRender();
			};
			refresh();
			const follow = setInterval(refresh, FOLLOW_MS);
			follow.unref();
			const close = () => {
				clearInterval(follow);
				done();
			};
			input.onEscape = close;
			const sendHint = (run: Run) => (!steerable() ? "read-only" : team ? `enter sends it through team ${team.name}` : isLive(run) ? "enter steers it" : "enter gives it a new task");
			return {
				refresh,
				render(width: number): string[] {
					const run = current();
					const rows = Math.max(1, (tui.terminal?.rows ?? 24) - MARGIN_ROWS - 3);
					const body = lines.flatMap((line) => wrapTextWithAnsi(line, Math.max(1, width)));
					const head = `${theme.bold(run.name)} ${theme.fg("dim", `[${kindOf(run)}] ${run.state} \u00b7 ${sendHint(run)} \u00b7 esc closes`)}`;
					return [head, ...body.slice(-rows), ...(steerable() ? [status, ...input.render(width)] : [])].map((line) => truncateToWidth(line, width));
				},
				handleInput(data: string): void {
					if (keybindings.matches(data, "tui.select.cancel")) close();
					else if (steerable()) input.handleInput(data);
				},
				invalidate() {
					input.invalidate();
				},
			};
		},
		{ overlay: true, overlayOptions: { width: "90%", maxHeight: "90%" } },
	);
}

export function registerForkPicker(pi: ExtensionAPI, steer: Steer, registry: Registry = registryOf(), live?: Pick<LiveView, "pending">) {
	pi.registerCommand("forks", { description: "Pick a background fork, view its transcript and steer it", handler: (_args, ctx) => openForks(pi, ctx, registry, steer, live) });
	pi.registerShortcut(SHORTCUT, { description: "Pick a background fork, view its transcript and steer it", handler: (ctx) => openForks(pi, ctx, registry, steer, live) });
}
