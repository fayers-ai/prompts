// Adds the compact_now tool, which ends the turn, replaces the session context with a summary and then continues the task. It refuses while the run the user's last message started has no reply text yet, unless a compaction note arrived after that message or the context is past ceiling_tokens, and then the continue message quotes it. The continue message also lists the last reload, restart and directory change the session finished.
// The summary also gets a digest of the user and assistant text since the last compaction, capped at 4000 tokens. After a compaction whose summary has no digest, such as pi's own, it sends the digest as a hidden message that starts no turn.
// A call refused for a missing reply is queued and runs when the run ends.
// No llm-prompts compaction starts while another, its own or pi's, runs in the session.
// Also appends a note to a main session's tool result once per start or compaction, when it has run compactTurns turns or compactMinutes minutes since then, or holds compactTokens context tokens (at most 3/4 of the model's context window), to compact and push more work to forks.
// Tools: compact_now (params: instructions)
// Features: compact-note
// Config: compactTurns, compactMinutes and compactTokens in pi-context/forks.json (from `compact_turns`, `compact_minutes` and `compact_tokens` under `[session]` in config.toml). Without compactTurns and compactMinutes the note is off
// Config: config.toml [context] ceiling_tokens (context tokens past which compact_now needs no reply text, default 160000)
// Env: PI_CONTEXT_CHILD (set in a delegate, which replies to its lead in its required format), PI_CONTEXT_FORK_MODE (scope inherited needs warm)
import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent";
import { Type } from "typebox";
import { CONTINUE_MESSAGE as CD_CONTINUE } from "./llm-prompts/cd.ts";
import { COMPACT_FAILED, CONTINUE_PREFIX, INSTRUCTIONS_DESCRIPTION, LONG_SESSION, noteText } from "./core/session/compact.js";
import { chatDigest, DIGEST_HEADING, DIGEST_NOTE, DIGEST_TYPE, withDigest } from "./pi-context/compact/digest.ts";
import { firstOwnEntryId, isWarmFork, NOT_WARM } from "./pi-context/compact/inherited.ts";
import { branchOf } from "./pi-context/branch.ts";
import { CONTINUE_TYPE, sendContinue } from "./pi-context/continue.ts";
import { installedSetting, installedValue } from "./pi-context/installed.ts";
import { CONTINUE_MESSAGE as RELOAD_CONTINUE } from "./llm-prompts/reload-now.ts";
import { CONTINUE_MESSAGE as RESTART_CONTINUE } from "./llm-prompts/restart.ts";

const PARAMETERS = Type.Object({
	instructions: Type.String({
		description: INSTRUCTIONS_DESCRIPTION,
	}),
	scope: Type.Optional(Type.Literal("inherited", { description: "Only in a warm fork: the summary replaces only the context inherited from main, and your own work stays." })),
});

export const continueMessage = (unanswered?: string, done: string[] = []) =>
	CONTINUE_PREFIX +
	(process.env.PI_CONTEXT_CHILD ? "reply to your lead in your required format." : "end the turn with no reply text.") +
	(done.length ? ` Already done: ${done.join(", ")}. Do not run them again for the changes before them.` : "") +
	(unanswered === undefined ? "" : ` The user's last message has no reply yet. Reply to it: ${JSON.stringify(unanswered)}`);

export { COMPACT_FAILED };
/** Part of the context window the token limit stays under, so the note fires before pi auto-compacts at the window less its 16384-token reserve. */
const WINDOW_FRACTION = 0.75;
const COMPACTION_NOTE = /^\[[a-z-]+\] [\s\S]*\bcompact_now\b/;
const NO_REPLY = "Compaction refused: this turn has no reply to the user's last message yet. First write your reply to it as text. The compaction is queued and runs when this run ends, so do not call compact_now again.";

type Entry = { type: string; customType?: string; content?: unknown; timestamp?: string; message?: { role?: string; content?: unknown } };

/** Session actions whose continue message shows they finished, so a summary that still names them as next does not make the session redo them. */
const SESSION_ACTIONS: [string, string][] = [
	[RELOAD_CONTINUE, "reload"],
	[RESTART_CONTINUE, "restart"],
	[CD_CONTINUE, "directory change"],
];

/** The last time each session action finished on the branch, as "<action> at HH:MM UTC", in branch order. */
const doneActions = (entries: Entry[]) => {
	const last = new Map<string, string>();
	for (const entry of entries) {
		const hidden = entry.type === "custom_message" && entry.customType === CONTINUE_TYPE;
		if (!entry.timestamp || !(hidden || (entry.type === "message" && entry.message?.role === "user"))) continue;
		const action = SESSION_ACTIONS.find(([text]) => textOf(hidden ? entry.content : entry.message?.content) === text)?.[1];
		if (!action) continue;
		last.delete(action);
		last.set(action, `${action} at ${new Date(entry.timestamp).toISOString().slice(11, 16)} UTC`);
	}
	return [...last.values()];
};
const parts = (content: unknown): { type?: string; text?: unknown }[] => (Array.isArray(content) ? content : [{ type: "text", text: content }]);
const textsOf = (content: unknown) => parts(content).flatMap((part) => (part?.type === "text" ? [String(part.text ?? "")] : []));
const textOf = (content: unknown) => textsOf(content).join("");
const carriesNote = (entry: Entry) => (entry.type === "custom_message" || entry.message?.role === "toolResult") && textsOf(entry.message?.content ?? (entry as { content?: unknown }).content).some((text) => COMPACTION_NOTE.test(text));
const isFinishedReply = (entry: Entry | undefined) => entry?.message?.role === "assistant" && !parts(entry.message.content).some((part) => part?.type === "toolCall");
const DONE_SUFFIX = / Already done: [^"]*\. Do not run them again for the changes before them\.$/;
const extensionSent = (text: string) =>
	text.startsWith(COMPACT_FAILED) || [continueMessage(), RELOAD_CONTINUE, CD_CONTINUE, RESTART_CONTINUE].includes(text.replace(DONE_SUFFIX, ""));

/** Whether the custom message at `index` is a continue note or follows a finished reply, so the run it starts has no user message to answer. */
const endsRun = (messages: Entry[], index: number) => {
	if (messages[index].customType === CONTINUE_TYPE) return true;
	let before = index - 1;
	while (before >= 0 && messages[before].type === "custom_message") before--;
	return before < 0 || isFinishedReply(messages[before]);
};

/** The text of the user's last message, and whether a compaction note followed it, when the run it started still has no assistant reply text, else undefined. A run starts at a user message, or at a custom message that follows a finished reply (a fork result, a work notice). Custom messages sent with the user's message or steered in mid-run, and the continue messages extensions send as the user, do not count. */
const unansweredText = (entries: Entry[]) => {
	const messages = entries.filter((entry) => entry.type === "message" || entry.type === "custom_message");
	for (let index = messages.length - 1; index >= 0; index--) {
		const { message } = messages[index];
		if (message?.role === "user") {
			const text = textOf(message.content);
			const later = messages.slice(index + 1);
			return extensionSent(text) || later.some((entry) => entry.message?.role === "assistant" && textOf(entry.message.content).trim()) ? undefined : { text, noted: later.some(carriesNote) };
		}
		if (messages[index].type === "custom_message" && endsRun(messages, index)) return undefined;
	}
	return undefined;
};

const RUNNING: unique symbol = Symbol.for("llm-prompts.compacting");
/** The session managers of the sessions with a compaction running, ours or pi's own. Every loaded copy of this file shares it through globalThis. */
const shared = globalThis as { [RUNNING]?: WeakSet<object> };
const running = shared[RUNNING] ?? new WeakSet<object>();
shared[RUNNING] = running;
const sessionOf = (ctx: Pick<ExtensionContext, "sessionManager">) => ctx.sessionManager;
const isCompacting = (ctx: Pick<ExtensionContext, "sessionManager">) => running.has(sessionOf(ctx));

/** Calls ctx.compact unless a compaction runs in the session. Returns whether it started. */
function startCompact(ctx: ExtensionContext, options: NonNullable<Parameters<ExtensionContext["compact"]>[0]>) {
	const id = sessionOf(ctx);
	if (running.has(id)) return false;
	running.add(id);
	ctx.compact({
		...options,
		onComplete: (result) => {
			running.delete(id);
			options.onComplete?.(result);
		},
		onError: (error) => {
			running.delete(id);
			options.onError?.(error);
		},
	});
	return true;
}

/** Compacts with pi's own summary, then sends the continue message, which quotes the user's last message when it has no reply yet. */
export function compactAndContinue(pi: Pick<ExtensionAPI, "sendMessage">, ctx: ExtensionContext) {
	const branch = branchOf(ctx.sessionManager) as unknown as Entry[];
	startCompact(ctx, {
		onComplete: () => sendContinue(pi, continueMessage(unansweredText(branch)?.text, doneActions(branch))),
		onError: (error) => sendContinue(pi, `${COMPACT_FAILED}${error.message}. Continue the task.`),
	});
}

export default function (pi: ExtensionAPI) {
	let pendingSummary: string | undefined;
	let pendingScope: "inherited" | undefined;
	let requested: { instructions: string; unanswered?: string; done: string[]; scope?: "inherited" } | undefined;
	let deferred: string | undefined;
	/** A request whose turn ended. It starts at agent_end, as the loop may already stream the next request and a compaction aborts it. */
	let ready: { instructions: string; unanswered?: string; done: string[]; scope?: "inherited" } | undefined;
	let callResultEntryId: string | undefined;
	let shutDown = false;

	const notify = (ctx: ExtensionContext, message: string, level: "info" | "error" = "info") => {
		if (ctx.hasUI) ctx.ui.notify(message, level);
	};

	/** Runs a compaction callback only before session_shutdown, since a reload or session replacement then leaves its ctx and pi stale, and they throw on use. */
	const whileLive = (callback: () => void) => {
		if (!shutDown) callback();
	};

	pi.on("session_shutdown", () => {
		shutDown = true;
	});

	pi.on("tool_result", (event, ctx) => {
		const maxTurns = installedValue("compactTurns");
		const maxMinutes = installedValue("compactMinutes");
		const maxTokens = installedValue("compactTokens");
		if (event.parentToolCallId || process.env.PI_CONTEXT_CHILD || typeof maxTurns !== "number" || typeof maxMinutes !== "number") return;
		const branch = branchOf(ctx.sessionManager);
		const start = branch.map((entry) => entry.type).lastIndexOf("compaction");
		const segment = branch.slice(start + 1);
		const turns = segment.filter((entry) => entry.type === "message" && entry.message.role === "assistant").length;
		const minutes = segment.length ? Math.floor((Date.now() - Date.parse(segment[0].timestamp)) / 60_000) : 0;
		const usage = ctx.getContextUsage();
		const tokens = usage?.tokens ?? 0;
		const tokenLimit = typeof maxTokens === "number" && usage?.contextWindow ? Math.min(maxTokens, usage.contextWindow * WINDOW_FRACTION) : maxTokens;
		if ((turns < maxTurns && minutes < maxMinutes && (typeof tokenLimit !== "number" || tokens < tokenLimit)) || segment.some((entry) => entry.type === "message" && entry.message.role === "toolResult" && textOf(entry.message.content).includes(LONG_SESSION))) return;
		const text = noteText(turns, minutes, `, and holds ${tokens} context tokens`);
		return { content: [...event.content, { type: "text" as const, text }] };
	});

	pi.on("session_before_compact", (event) => {
		const summary = pendingSummary;
		const scope = pendingScope;
		pendingSummary = undefined;
		pendingScope = undefined;
		if (summary === undefined || event.customInstructions !== summary) return;
		const entries = event.branchEntries;
		if (scope === "inherited") {
			const firstKeptEntryId = firstOwnEntryId(entries);
			return firstKeptEntryId === undefined ? { cancel: true } : { compaction: { summary, firstKeptEntryId, tokensBefore: event.preparation.tokensBefore } };
		}
		const callIndex = entries.findIndex((entry) => entry.id === callResultEntryId);
		const entryAfterCall = callIndex < 0 ? undefined : entries[callIndex + 1];
		const isLaterCut =
			entryAfterCall !== undefined &&
			!(entryAfterCall.type === "message" && entryAfterCall.message.role === "toolResult") &&
			entries.findIndex((entry) => entry.id === entryAfterCall.id) >
				entries.findIndex((entry) => entry.id === event.preparation.firstKeptEntryId);
		const keptId = isLaterCut ? entryAfterCall.id : event.preparation.firstKeptEntryId;
		return {
			compaction: {
				summary: withDigest(summary, entries, keptId),
				firstKeptEntryId: keptId,
				tokensBefore: event.preparation.tokensBefore,
			},
		};
	});

	/** Any compaction, ours or pi's own, replaces a queued one. */
	pi.on("session_before_compact", (_event, ctx) => {
		running.add(sessionOf(ctx));
		deferred = undefined;
	});
	pi.on("session_compact", (event, ctx) => {
		running.delete(sessionOf(ctx));
		const { summary, firstKeptEntryId } = event.compactionEntry;
		if (summary.includes(DIGEST_HEADING)) return;
		const digest = chatDigest(branchOf(ctx.sessionManager) as unknown as Parameters<typeof chatDigest>[0], firstKeptEntryId);
		if (!digest) return;
		const content = digest.replace(DIGEST_HEADING, `${DIGEST_HEADING}\n\n${DIGEST_NOTE}`);
		// A retry after overflow continues the run at once, so a steer lands before its request. Otherwise a queued message would start a turn.
		pi.sendMessage({ customType: DIGEST_TYPE, content, display: false }, event.willRetry ? { deliverAs: "steer" } : { triggerTurn: false });
	});
	pi.on("session_compact_failed", (_event, ctx) => { running.delete(sessionOf(ctx)); });

	const startCompaction = (ctx: ExtensionContext, { instructions, unanswered, done, scope }: { instructions: string; unanswered?: string; done: string[]; scope?: "inherited" }) => {
		deferred = undefined;
		if (isCompacting(ctx)) return;
		pendingSummary = instructions;
		pendingScope = scope;
		notify(ctx, "Compaction started");
		startCompact(ctx, {
			customInstructions: instructions,
			onComplete: () => {
				whileLive(() => {
					notify(ctx, "Compaction completed");
					sendContinue(pi, continueMessage(unanswered, done));
				});
			},
			onError: (error) => {
				pendingSummary = undefined;
				pendingScope = undefined;
				whileLive(() => {
					notify(ctx, `Compaction failed: ${error.message}`, "error");
					sendContinue(pi, `${COMPACT_FAILED}${error.message}. Continue the task.`);
				});
			},
		});
	};

	pi.on("turn_end", (event) => {
		const request = requested;
		const callIndex = event.toolResults.findIndex((result) => result.toolName === "compact_now");
		if (request === undefined || callIndex < 0) return;
		requested = undefined;
		callResultEntryId = event.toolResultEntryIds[callIndex];
		ready = request;
	});

	/** Runs a compaction that was refused for a missing reply, once the run ends. An aborted or errored run drops it. */
	pi.on("agent_end", (event, ctx) => {
		const request = ready;
		ready = undefined;
		const instructions = deferred;
		deferred = undefined;
		const last = [...(event.messages as { role?: string; stopReason?: string }[])].reverse().find((message) => message.role === "assistant");
		if (last?.stopReason === "aborted" || last?.stopReason === "error") return;
		if (request) return startCompaction(ctx, request);
		if (instructions === undefined) return;
		const branch = branchOf(ctx.sessionManager) as unknown as Entry[];
		callResultEntryId = undefined;
		startCompaction(ctx, { instructions, done: doneActions(branch) });
	});

	pi.registerTool({
		name: "compact_now",
		label: "Compact now",
		description:
			"Compact this session's context. It ends the turn at once. `instructions` is the summary that replaces the old context. It follows the context-window rule for summaries: goals, then open tasks, asks and decisions, naming each memory entity it names (an in-progress `task/`, or any other entity a later step writes) with the project of its last memory read or write, with each PR, issue, CI or merge state timed or left out, and each action it names marked done with its time, or pending. Messages that arrive later stay in context. The session continues automatically after compaction.",
		promptSnippet: "Compact the session context with a model-written summary",
		parameters: PARAMETERS,
		async execute(_toolCallId, params, _signal, _onUpdate, ctx) {
			if (params.scope === "inherited" && !isWarmFork()) return { content: [{ type: "text", text: NOT_WARM }], details: {}, isError: true };
			const branch = branchOf(ctx.sessionManager) as unknown as Entry[];
			const unanswered = process.env.PI_CONTEXT_CHILD ? undefined : unansweredText(branch);
			deferred = undefined;
			if (unanswered && !unanswered.noted && (ctx.getContextUsage?.()?.tokens ?? 0) < installedSetting("ceilingTokens")) {
				deferred = params.instructions;
				return { content: [{ type: "text", text: NO_REPLY }], details: {}, isError: true };
			}
			requested = { instructions: params.instructions, scope: params.scope, unanswered: unanswered?.text, done: doneActions(branch) };
			return {
				content: [{ type: "text", text: "Compaction requested. The turn ends and pi compacts now, then sends a message to continue." }],
				details: {},
				terminate: true,
			};
		},
	});
}
