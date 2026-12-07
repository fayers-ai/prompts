// Pins the questions awaiting the user in a widget above the editor, so messages need not restate them, resolves them when the user answers an ask_user call that names them, and restores the restate rule when there is no UI.
// Commands: /answer [<id> [<text>]] (also ctrl+shift+a)
import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent";
import { Type } from "typebox";
import { askEvent, askLines, listAsks as listAskEvents, openAsks as openAskEvents, type Ask, type AskEvent, type AskOption as Option } from "./core/asks.js";
import { branchOf } from "./pi-context/branch.ts";
import { DOT, PANEL_SET_EVENT, panel } from "./pi-context/panel.ts";

const ENTRY_TYPE = "pending-asks";
const WIDGET_KEY = "pending-asks";
const RULE_TYPE = "pending-asks-rule";
const REMIND_TYPE = "pending-asks-remind";
const REMIND_TURNS = 5;
const ANSWER_SHORTCUT = "ctrl+shift+a";
const ASK_USER_TOOL = "ask_user";
const RESTATE_RULE = `Where something awaits the user's decision, MUST restate EVERY pending ask in full in each message until it is answered. MUST NOT back-reference them ("the two from earlier", "the previous proposal").`;

type AskEntry = { type: string; customType?: string; message?: { role?: string }; data?: { action?: "add" | "resolve"; id?: string; text?: string; options?: Option[] } };
const OWN_ANSWER = "Type my own answer";

const askEvents = (entries: AskEntry[]): AskEvent[] => entries.flatMap((entry) => (entry.type === "custom" && entry.customType === ENTRY_TYPE && entry.data ? [entry.data as AskEvent] : []));

/** The asks added and not yet resolved on the branch, oldest first. */
export const openAsks = (entries: AskEntry[]): Ask[] => openAskEvents(askEvents(entries));

/** The open asks of the branch, one per line, as the bare word `asks` shows them. */
export const listAsks = (entries: AskEntry[]): string => listAskEvents(askEvents(entries));

type AskContext = Pick<ExtensionContext, "hasUI" | "ui" | "sessionManager">;
const branchEntries = (ctx: Pick<ExtensionContext, "sessionManager">) => branchOf(ctx.sessionManager) as unknown as AskEntry[];

let lastCtx: AskContext | undefined;

/** Sets the widget again after every tool result and every other panel's refresh too: pi stacks widgets in the order each was last set, so this keeps the asks next to the editor, below the widgets other tools set. */
const refresh = (ctx: AskContext) => {
	if (!ctx.hasUI) return;
	lastCtx = ctx;
	const asks = openAsks(branchEntries(ctx));
	ctx.ui.setWidget(
		WIDGET_KEY,
		asks.length
			? panel((theme) => ({
					title: "Pending asks",
					meta: `${asks.length}${DOT}/answer`,
					rows: asks.map((ask) => ({ label: theme.fg("accent", ask.id), text: ask.text })),
				}))
			: undefined,
	);
};

const resolveAsk = (pi: Pick<ExtensionAPI, "appendEntry">, ctx: AskContext, id: string) => {
	pi.appendEntry(ENTRY_TYPE, { action: "resolve", id });
	refresh(ctx);
};

/** The reminder of the open asks: once after a compaction on a branch that has used asks, as its summary may name asks resolved since, else once this prompt is at least `REMIND_TURNS` user turns after the last reminder or the oldest open ask. */
function reminder(entries: AskEntry[]): string | undefined {
	const asks = openAsks(entries);
	const reminded = entries.map((entry) => entry.customType === REMIND_TYPE).lastIndexOf(true);
	if (askEvents(entries).length && entries.map((entry) => entry.type === "compaction").lastIndexOf(true) > reminded)
		return asks.length
			? `[asks] after compaction, the open asks are: ${asks.map((ask) => ask.id).join(", ")}. Any other ask the summary names is resolved.`
			: "[asks] after compaction, no asks are open. Any ask the summary names is resolved.";
	if (!asks.length) return undefined;
	const since = entries
		.map((entry) => entry.customType === REMIND_TYPE || (entry.customType === ENTRY_TYPE && entry.data?.action === "add" && entry.data.id === asks[0].id))
		.lastIndexOf(true);
	const turns = entries.slice(since + 1).filter((entry) => entry.type === "message" && entry.message?.role === "user").length + 1;
	if (turns < REMIND_TURNS) return undefined;
	return `[asks] still open: ${asks.map((ask) => ask.id).join(", ")}. Resolve any you have answered, re-ask through ask_user any that block work, naming each id, and leave the rest.`;
}

async function answer(pi: ExtensionAPI, ctx: AskContext, args: string): Promise<void> {
	const asks = openAsks(branchEntries(ctx));
	if (!asks.length) return ctx.ui.notify("no pending asks", "info");
	const [, id = "", given = ""] = args.trim().match(/^(\S*)\s*([\s\S]*)$/) ?? [];
	let ask = asks.find((open) => open.id === id);
	if (id && !ask) return ctx.ui.notify(`unknown ask "${id}"`, "error");
	if (!ask) ask = asks[askLines(asks).indexOf((await ctx.ui.select("Answer which ask?", askLines(asks))) ?? "")];
	if (!ask) return;
	const prompt = `Answer to ${ask.id}: ${ask.text}`;
	const choices = (ask.options ?? []).map((option) => (option.description ? `${option.title} - ${option.description}` : option.title));
	const picked = given || !choices.length ? undefined : await ctx.ui.select(prompt, [...choices, OWN_ANSWER]);
	if (choices.length && !given && picked === undefined) return;
	const chosen = ask.options?.[choices.indexOf(picked ?? "")]?.title;
	const reply = given || chosen || ((await ctx.ui.input(prompt)) ?? "").trim();
	if (!reply) return;
	resolveAsk(pi, ctx, ask.id);
	pi.sendUserMessage(`Answer to ${ask.id}: ${reply}`, { deliverAs: "steer" });
}

type AskUserInput = { question?: string; context?: string; questions?: { question?: string }[] };

/** The ids of the asks whose id an ask_user call's question or context names as a whole word. */
const namedAsks = (asks: Ask[], input: AskUserInput): string[] => {
	const words = new Set([input.question, input.context, ...(input.questions ?? []).map((q) => q.question)].join(" ").split(/\W+/));
	return asks.flatMap((ask) => (words.has(ask.id) ? [ask.id] : []));
};

function remindMessage(ctx: ExtensionContext) {
	const content = reminder(branchEntries(ctx));
	return content ? { customType: REMIND_TYPE, content, display: false } : undefined;
}

function sendReminder(pi: Pick<ExtensionAPI, "sendMessage">, ctx: ExtensionContext) {
	const message = remindMessage(ctx);
	if (message) pi.sendMessage(message, { deliverAs: "steer" });
}

export default function (pi: ExtensionAPI) {
	pi.events.on(PANEL_SET_EVENT, () => lastCtx && refresh(lastCtx));
	pi.on("session_start", (_event, ctx) => refresh(ctx));
	pi.on("session_tree", (_event, ctx) => refresh(ctx));

	const namedByAskUser = new Map<string, string[]>();
	pi.on("tool_call", (event, ctx) => {
		if (event.toolName === ASK_USER_TOOL) namedByAskUser.set(event.toolCallId, namedAsks(openAsks(branchEntries(ctx)), event.input as AskUserInput));
	});

	pi.on("tool_result", (event, ctx) => {
		const answered = namedByAskUser.get(event.toolCallId);
		namedByAskUser.delete(event.toolCallId);
		if (answered && !event.isError && !(event.details as { cancelled?: boolean } | undefined)?.cancelled) {
			for (const { id } of openAsks(branchEntries(ctx))) if (answered.includes(id)) resolveAsk(pi, ctx, id);
		}
		refresh(ctx);
	});

	pi.on("session_compact", (_event, ctx) => sendReminder(pi, ctx));

	pi.on("before_agent_start", (_event, ctx) => {
		const message = remindMessage(ctx);
		if (message) return { message };
	});

	pi.on("before_agent_start", (_event, ctx) => {
		if (ctx.hasUI || branchEntries(ctx).some((entry) => entry.customType === RULE_TYPE)) return undefined;
		return { message: { customType: RULE_TYPE, content: `${RESTATE_RULE} This overrides any rule against restating pinned asks.`, display: false } };
	});

	pi.registerTool({
		name: "asks",
		label: "Asks",
		description: "Pin an action or decision only the user can take (add, which returns its id), or remove it by that id once answered (resolve). Pinned asks show above the editor. An answered ask_user call resolves the asks whose id its question or context names.",
		parameters: Type.Object({
			action: Type.Union([Type.Literal("add"), Type.Literal("resolve")]),
			text: Type.Optional(Type.String()),
			options: Type.Optional(
				Type.Array(Type.Object({ title: Type.String(), description: Type.Optional(Type.String()) }), {
					description: "Choices the user picks from when answering, as in ask_user. Only with add",
				}),
			),
			id: Type.Optional(Type.String({ description: "The ask to resolve. Not allowed with add" })),
		}),
		async execute(_toolCallId, params, _signal, _onUpdate, ctx) {
			const { event, confirmation } = askEvent(askEvents(branchEntries(ctx)), params);
			if (event) pi.appendEntry(ENTRY_TYPE, event);
			refresh(ctx);
			return { content: [{ type: "text" as const, text: confirmation }], details: {} };
		},
	});

	pi.registerCommand("answer", {
		description: "Answer a pending ask: /answer [<id> [<text>]]",
		handler: (args, ctx) => answer(pi, ctx, args),
	});

	pi.registerShortcut(ANSWER_SHORTCUT, {
		description: "Answer a pending ask",
		handler: (ctx) => answer(pi, ctx, ""),
	});
}
