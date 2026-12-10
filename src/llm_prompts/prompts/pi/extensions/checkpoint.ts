// Adds the checkpoint tool: mark a point, then rewind to replace the work since a mark, an earlier tool call, the last user message, the previous exchange or a fork's start with a summary or the raw tool results. The fold keeps the text of replies already sent, and its message says they were sent. A new summary fold replaces earlier folds it removes, and a raw fold keeps their text. A fold shows collapsed to one line until expanded or clicked. A summary rewind folds raw instead when its summary has more than SUMMARY_SLACK_TOKENS tokens over the steps it folds.
// Also appends a short checkpoint reminder to a tool result each time another threshold of context growth builds up since the last checkpoint call or compaction, across user messages and reloads. Only the first reminder after a checkpoint call carries the advice.
// It also names the mark or tool call to rewind to, when that growth costs more to carry than a rewind costs, again after each further threshold.
// A fold keeps fork results and wake notes in place.
// Config: config.toml [context] fold_shape ("result" carries the fold in the rewind tool result instead of a separate message)
// Config: config.toml [context] nudge_tokens (tokens of context growth per nudge, default 25000)
// Config: config.toml [context] ceiling_tokens (context tokens at which a main session is told once to rewind, then compact, default 160000)
// Config: config.toml [context] pace_minutes (minutes left before the context limit at which a main session gets a pace note, default [15, 5]. The limit is the lower of ceiling_tokens and the window minus compaction.reserveTokens)
// A pace note also reports a 50% or larger change of the session tree's token rate, at most once per 10 minutes. Its numbers come from context-total's "llm-prompts:pace" event, and the ceiling reminder replaces it in the same result.
// Env: PI_CONTEXT_CHECKPOINT_NUDGE (off stops the reminders in delegates, which PI_CONTEXT_CHILD marks), PI_CACHE_RETENTION (long prices cache writes at the one hour rate), AWS_BEDROCK_FORCE_CACHE (1 gives Bedrock models with no Claude name cache points)
import { calculateCost, type Api, type Model, type Usage } from "@earendil-works/pi-ai";
import type { ExtensionAPI, ExtensionContext, MessageRenderer } from "@earendil-works/pi-coding-agent";
import { Box, Text } from "@earendil-works/pi-tui";
import { Type } from "typebox";
import { newPaceState, PACE_EVENT, paceNote, DEFAULT_PACE_MINUTES, type PaceSample } from "./pi-context/pace/note.ts";
import { installedOr } from "./pi-context/installed.ts";
import { recordMainTools } from "./pi-context/registry.ts";
import { branchOf, projectedOf } from "./pi-context/branch.ts";
import { clickToOpen, forgetClick } from "./pi-context/click-open.ts";
import { DEFAULT_GROWTH_TOKENS, foldRegion, growthTracker, sentText, textTokens, type Block, type Details, type Entry, type Message, type Projected } from "./pi-context/pace/growth.ts";

type Mark = { name: string; resultEntryId: string; callId: string };
type Call = { name: string; callId: string; args: unknown };

const RECENT_CALLS = 5;
const KEEP_USING_CHECKPOINTS = "Keep using checkpoints: rewind each finished task or detour, not just the last few calls.";
const LEGACY_KEEP_USING = "Keep using checkpoints: rewind after each detour.";
const RESERVED_NAMES = ["user", "turn"];
const STARTED_FORK = /(?:^|[\s"'[,])(?:started|queued|waiting) (?:fork|cold worker) ([a-z0-9-]{1,24})(?=[\s("']|$)/g;
const FOLD_HEADER = /^\[checkpoint (?:summary|raw) to "[^"]*"\]/;
const FOLD_TYPE = "checkpoint-fold";

const text = (content: Message["content"]): string =>
	typeof content === "string" ? content : (content ?? []).map((block) => block.text ?? "").join("\n");

const callIds = (message?: Message): string[] =>
	(Array.isArray(message?.content) ? message.content : []).flatMap((block) => (block.type === "toolCall" && block.id ? [block.id] : []));

const isCheckpointResult = (message: Message | undefined, action: Details["action"]): boolean =>
	message?.role === "toolResult" && message.toolName === "checkpoint" && message.details?.action === action;

const isFold = (message: Message): boolean => message.customType === FOLD_TYPE || isCheckpointResult(message, "rewind");

/** A fold's text without its trailing checkpoint reminder, which the new fold adds once. */
const foldOutcome = (message: Message): string => {
	const fold = text(message.content);
	const suffix = [KEEP_USING_CHECKPOINTS, LEGACY_KEEP_USING].find((line) => fold.endsWith(`\n\n${line}`));
	return suffix ? fold.slice(0, -suffix.length - 2) : fold;
};

function visibleMarks(entries: Projected[]): Mark[] {
	return entries.flatMap(({ sourceEntry, messages }) =>
		isCheckpointResult(sourceEntry.message, "mark") && messages.length > 0
			? [{ name: sourceEntry.message?.details?.name ?? "", resultEntryId: sourceEntry.id, callId: sourceEntry.message?.toolCallId ?? "" }]
			: [],
	);
}

/** Visible non-checkpoint tool calls, newest first. */
function recentCalls(entries: Projected[]): Call[] {
	return entries
		.filter((entry) => entry.messages.length > 0 && entry.sourceEntry.message?.role === "assistant")
		.flatMap(({ sourceEntry }) => (Array.isArray(sourceEntry.message?.content) ? sourceEntry.message.content : []).filter((block) => block.type === "toolCall" && block.id && block.name !== "checkpoint"))
		.map((block) => ({ name: block.name ?? "", callId: block.id ?? "", args: block.arguments }))
		.reverse();
}

/** The forks each visible call started, newest call first: a fork call's own name or generated name, and the forks a codemode result reports started. */
function forkStarts(entries: Projected[]): { callId: string; names: string[] }[] {
	const results = entries.filter((entry) => entry.messages.length > 0 && entry.sourceEntry.message?.role === "toolResult").map((entry) => entry.sourceEntry.message as Message);
	return recentCalls(entries).flatMap((call) => {
		if (call.name !== "fork" && call.name !== "codemode") return [];
		const result = results.find((message) => message.toolCallId === call.callId);
		const named = [(result?.details as { name?: unknown } | undefined)?.name, (call.args as { name?: unknown } | undefined)?.name];
		const names = call.name === "fork" ? named.filter((name): name is string => typeof name === "string") : [];
		names.push(...[...text(result?.content).matchAll(STARTED_FORK)].map((match) => match[1]));
		return names.length ? [{ callId: call.callId, names: [...new Set(names)] }] : [];
	});
}

/** The call id a rewind target names: a mark, `-N` (the Nth call back), `<tool>#<n>` (the nth call of that tool back), `call:<toolCallId>` (that exact call) or `fork:<name>` (the latest call that started that fork). */
function resolve(entries: Projected[], target: string): string | undefined {
	const mark = visibleMarks(entries).find((candidate) => candidate.name === target);
	if (mark) return mark.callId;
	const calls = recentCalls(entries);
	const fork = /^fork:(.+)$/.exec(target);
	if (fork) return forkStarts(entries).find((start) => start.names.includes(fork[1]))?.callId;
	const exact = /^call:(.+)$/.exec(target);
	if (exact) return calls.find((call) => call.callId === exact[1])?.callId;
	const back = /^-([1-9]\d*)$/.exec(target);
	if (back) return calls[Number(back[1]) - 1]?.callId;
	const named = /^([^#]+)#([1-9]\d*)$/.exec(target);
	return named ? calls.filter((call) => call.name === named[1])[Number(named[2]) - 1]?.callId : undefined;
}

function boundary(entries: Projected[], callId: string): number {
	const ids = callIds(entries.find((entry) => callIds(entry.sourceEntry.message).includes(callId))?.sourceEntry.message);
	return entries.reduce((last, entry, index) => (ids.includes(entry.sourceEntry.message?.toolCallId ?? "") ? index : last), -1);
}

/** The index of the last visible entry at or before `end` whose role is one of `roles`, or -1. */
const lastVisible = (entries: Projected[], roles: string[], end = entries.length - 1) =>
	entries.reduce((last, entry, index) => (index <= end && entry.messages.length > 0 && roles.includes(entry.sourceEntry.message?.role ?? "") ? index : last), -1);

/** Whether a tool other than checkpoint returned a result after the entry at `index`. */
const workAfter = (entries: Projected[], index: number) =>
	entries.slice(index + 1).some((entry) => entry.messages.length > 0 && entry.sourceEntry.message?.role === "toolResult" && entry.sourceEntry.message.toolName !== "checkpoint");

/** The last visible user message with work after it, else the first of the user messages that have none, or -1. A steer that asks for a rewind is such a last user message. */
function lastUser(entries: Projected[]): number {
	let user = lastVisible(entries, ["user"]);
	let earlier = lastVisible(entries, ["user"], user - 1);
	while (earlier >= 0 && !workAfter(entries, user)) [user, earlier] = [earlier, lastVisible(entries, ["user"], earlier - 1)];
	return user;
}

/** The index of the entry a rewind target keeps last, or undefined for an unknown target: `user` keeps the last user message with work after it and `turn` the one before it, or the last one where none is earlier. User messages from extensions count too, as session entries do not record who sent them. */
function start(entries: Projected[], target: string): number | undefined {
	const callId = resolve(entries, target);
	if (callId) return boundary(entries, callId);
	if (!RESERVED_NAMES.includes(target)) return;
	const user = lastUser(entries);
	const index = target === "user" || user < 0 ? user : lastVisible(entries, ["user"], user - 1);
	return index < 0 ? (user < 0 ? undefined : user) : index;
}

/** The built-in targets that resolve now, with the forks to rewind to. */
const builtIns = (entries: Projected[]): string[] => {
	const forks = [...new Set(forkStarts(entries).flatMap((start) => start.names))].map((name) => `fork:${name}`);
	return [
		...(start(entries, "user") === undefined ? [] : ["`user` for the last user message"]),
		...(start(entries, "turn") === undefined ? [] : ["`turn` for the previous exchange"]),
		...(forks.length ? [`\`fork:<name>\` for the start of a fork (${forks.join(", ")})`] : []),
	];
};

const since = (entries: Projected[], target: string): string => {
	if (target === "user" || (target === "turn" && lastVisible(entries, ["user"], lastUser(entries) - 1) < 0)) return "the last user message";
	if (target === "turn") return "the previous user message";
	if (visibleMarks(entries).some((mark) => mark.name === target)) return `mark "${target}"`;
	return target.startsWith("fork:") ? `fork "${target.slice(5)}" started` : `call "${target}"`;
};

function rawResults(messages: Message[]): string {
	const calls = new Map<string, Block>();
	for (const message of messages)
		for (const block of Array.isArray(message.content) ? message.content : []) if (block.type === "toolCall" && block.id) calls.set(block.id, block);
	return messages
		.flatMap((message) => {
			if (isFold(message)) return [foldOutcome(message)];
			if (message.role !== "toolResult" || message.toolName === "checkpoint") return [];
			return [`[${message.toolName} ${JSON.stringify(calls.get(message.toolCallId ?? "")?.arguments)}]\n${text(message.content)}`];
		})
		.join("\n\n");
}

export const SUMMARY_SLACK_TOKENS = 500;
const DEFAULT_RESERVE_TOKENS = 16384;
export const DEFAULT_CEILING_TOKENS = 160_000;

const readLimits = () => ({ nudge: installedOr("nudgeTokens", DEFAULT_GROWTH_TOKENS), ceiling: installedOr("ceilingTokens", DEFAULT_CEILING_TOKENS), pace: installedOr("paceMinutes", DEFAULT_PACE_MINUTES), shape: installedOr("foldShape", "message") });

/**
 * Cost invariant, at the active model's effective prices: a rewind pays once the run's tokens beyond the summary, read from cache by each expected later request,
 * outweigh writing and generating the summary and writing again the messages the rewind keeps after its target, such as fork results:
 * `(tokens - SUMMARY_TOKENS) * EXPECTED_REMAINING_REQUESTS * cacheRead > SUMMARY_TOKENS * (cacheWrite + output) + kept * (cacheWrite - cacheRead)`.
 */
export const EXPECTED_REMAINING_REQUESTS = 20;
export const SUMMARY_TOKENS = 1_000;
export const MIN_RUN_CALLS = 5;

const price = (model: Model<Api>, usage: Partial<Usage>) =>
	calculateCost(model, { input: 0, output: 0, cacheRead: 0, cacheWrite: 0, totalTokens: 0, ...usage, cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0, total: 0 } }).total;

/** Bedrock models that pi gives cache points, as its own `supportsPromptCaching` decides: Claude 3.5 Haiku, 3.7 Sonnet, 4.x and 5. */
const BEDROCK_CACHE_POINT_MODEL = /fable-5|opus-5|sonnet-5|haiku-5|-4-|claude-3-7-sonnet|claude-3-5-haiku/;

/** Whether pi asks this model for one hour cache writes under long retention: always on Anthropic unless its compat turns it off, and on Bedrock only for the models that get cache points, which a model with no Claude name gets when AWS_BEDROCK_FORCE_CACHE is 1, in the provider's env or the process env. */
function requestsOneHourWrites(model: Model<Api>, longRetention: boolean, forceCache: boolean): boolean {
	if (!longRetention) return false;
	if (model.api === "anthropic-messages") return (model.compat as { supportsLongCacheRetention?: boolean } | undefined)?.supportsLongCacheRetention !== false;
	const names = [model.id, model.name].map((name) => name?.toLowerCase().replace(/[\s_.:]+/g, "-") ?? "");
	if (model.api !== "bedrock-converse-stream") return false;
	return names.some((name) => name.includes("claude")) ? names.some((name) => BEDROCK_CACHE_POINT_MODEL.test(name)) : forceCache;
}

/** AWS_BEDROCK_FORCE_CACHE as pi's Bedrock provider reads it: the model provider's own env from `auth.json` first, then the process env. */
async function bedrockForcesCache(ctx: ExtensionContext, model: Model<Api>): Promise<boolean> {
	const auth = await ctx.modelRegistry.getApiKeyAndHeaders(model);
	return ((auth.ok ? auth.env?.AWS_BEDROCK_FORCE_CACHE : undefined) || process.env.AWS_BEDROCK_FORCE_CACHE) === "1";
}

/** The usage of the summary request, classified as pi does: a model that prices cache writes writes them, and any other model bills the fresh tokens as input. */
function summaryUsage(model: Model<Api>, written: number, longRetention: boolean, forceCache: boolean): Partial<Usage> {
	if (!(model.cost.cacheWrite > 0)) return { input: written, output: SUMMARY_TOKENS };
	return { cacheWrite: written, cacheWrite1h: requestsOneHourWrites(model, longRetention, forceCache) ? written : 0, output: SUMMARY_TOKENS };
}

/** Prices through pi's `calculateCost`, so the context-size tier and the one hour cache-write rate apply. The `keptTokens` after the target follow the summary, so the summary request writes them again. */
function rewindPays(model: Model<Api>, runTokens: number, keptTokens: number, contextTokens: number, longRetention: boolean, forceCache: boolean): boolean {
	const context = Math.max(contextTokens, runTokens + keptTokens);
	const carried = Math.max(runTokens - SUMMARY_TOKENS, 0);
	const carryCost = EXPECTED_REMAINING_REQUESTS * (price(model, { cacheRead: context }) - price(model, { cacheRead: context - carried }));
	const rest = { cacheRead: context - runTokens };
	return carryCost > price(model, { cacheRead: rest.cacheRead - keptTokens, ...summaryUsage(model, SUMMARY_TOKENS + keptTokens, longRetention, forceCache) }) - price(model, rest);
}

/** The rewind target for the work since the anchor at `index`: a visible mark there, else the call before the first call after it, else that first call. Calls of the target's own batch stay, so they are not counted as removed. `kept` counts the messages after the anchor that a fold keeps: user messages, fork results and sent reply text. */
function rewindPlan(entries: Projected[], index: number, tokens: number) {
	const calls = recentCalls(entries);
	const after = recentCalls(entries.slice(index + 1));
	const first = after.at(-1);
	const anchor = entries[index]?.sourceEntry.message;
	const mark = isCheckpointResult(anchor, "mark") && entries[index].messages.length > 0 ? { target: anchor?.details?.name ?? "", callId: anchor?.toolCallId ?? "" } : undefined;
	const at = first ? calls.findIndex((call) => call.callId === first.callId) : -1;
	const before = at < 0 ? undefined : (calls[at + 1] ?? calls[at]);
	const target = mark ?? (before && { target: `call:${before.callId}`, callId: before.callId });
	if (!target) return;
	const kept = callIds(entries.find((entry) => callIds(entry.sourceEntry.message).includes(target.callId))?.sourceEntry.message);
	const region = foldRegion(entries, index);
	const stays = entries.slice(index + 1).filter((entry) => !region.includes(entry));
	const keptTokens = textTokens(...stays.flatMap((entry) => entry.messages.map((message) => message.content)), ...region.map(sentText));
	return { target: target.target, calls: after.filter((call) => !kept.includes(call.callId)).length, tokens, kept: keptTokens };
}

function nudge(pi: ExtensionAPI) {
	let limits = readLimits();
	let ceilingNudged = false;
	let pace: PaceSample | undefined;
	const paceState = newPaceState();
	pi.events.on(PACE_EVENT, (sample) => void (pace = sample as PaceSample));
	const growth = growthTracker(pi, (entry) => entry.type === "compaction" || (entry.message?.role === "toolResult" && entry.message.toolName === "checkpoint"));
	let run = { anchor: undefined as string | undefined, nudgedAt: 0, suggestedAt: undefined as number | undefined };
	const resetPace = () => void (pace = undefined);
	pi.on("session_compact", resetPace);
	pi.on("session_tree", resetPace);
	pi.on("agent_start", () => void (limits = readLimits()));
	pi.on("tool_result", async (event, ctx) => {
		if (event.parentToolCallId || event.toolName === "checkpoint") return;
		const measure = growth(ctx);
		if (run.anchor !== measure.anchor) run = { anchor: measure.anchor, nudgedAt: 0, suggestedAt: undefined };
		const tokens = measure.tokens + textTokens(event.content);
		const lines: string[] = [];
		if (tokens - run.nudgedAt >= limits.nudge) {
			const advice = run.nudgedAt === 0 ? " If the work since then is finished, checkpoint rewind to its start (`user`, `fork:<name>` or the call before it), not just the last few calls, with a summary before replying." : "";
			run.nudgedAt = tokens;
			lines.push(`[checkpoint] ~${Math.round(tokens / 1000)}K tokens of context since the last checkpoint.${advice}`);
		}
		const model = ctx.model as Model<Api> | undefined;
		const due = run.suggestedAt === undefined || tokens - run.suggestedAt >= limits.nudge;
		const plan = due && model ? rewindPlan(measure.entries, measure.index, tokens) : undefined;
		const longRetention = process.env.PI_CACHE_RETENTION === "long";
		const forceCache = model && plan && plan.calls >= MIN_RUN_CALLS && longRetention && model.api === "bedrock-converse-stream" && (await bedrockForcesCache(ctx, model));
		const contextTokens = ctx.getContextUsage?.()?.tokens ?? 0;
		const rewindNudge = model && plan && plan.calls >= MIN_RUN_CALLS && rewindPays(model, plan.tokens, plan.kept, contextTokens, longRetention, forceCache === true);
		if (rewindNudge) {
			run.suggestedAt = tokens;
			lines.push(`[checkpoint] rewind to ${JSON.stringify(plan.target)}: ${plan.calls} calls, ~${Math.round(plan.tokens / 1000)}K tokens that every later request would carry. checkpoint rewind with a summary costs less.`);
		}
		const { ceiling } = limits;
		let ceilingLine = false;
		if (contextTokens < ceiling) ceilingNudged = false;
		else if (!ceilingNudged && !rewindNudge && !process.env.PI_CONTEXT_CHILD) {
			ceilingNudged = ceilingLine = true;
			lines.push("[checkpoint] The context is past its ceiling. checkpoint rewind finished detours, then compact_now at the next task boundary.");
		}
		if (pace && !ceilingLine && !process.env.PI_CONTEXT_CHILD) {
			const reserve = (pi.getSettings() as { compaction?: { reserveTokens?: number } }).compaction?.reserveTokens ?? DEFAULT_RESERVE_TOKENS;
			const limit = Math.min(ceiling, pace.contextWindow ? pace.contextWindow - reserve : ceiling);
			const note = paceNote(paceState, pace, limit, pace.at, limits.pace);
			if (note) lines.push(note);
		}
		if (lines.length) return { content: [...event.content, ...lines.map((text) => ({ type: "text" as const, text }))], structuredContent: event.structuredContent };
	});
}

/** Shows a fold as one row naming its mode and target, which a click toggles, and leaves the expanded view to pi. */
export const renderFold: MessageRenderer = (message, { expanded, outputPad, keyHint }, theme) => {
	if (expanded) {
		forgetClick(message);
		return undefined;
	}
	const header = typeof message.content === "string" ? message.content.match(FOLD_HEADER)?.[0].slice(1, -1) : undefined;
	const row = new Box(outputPad, 0, (text) => theme.bg("customMessageBg", text));
	row.addChild(new Text(`${theme.fg("customMessageText", header ?? FOLD_TYPE)} (${keyHint("app.tools.expand", "to expand")})`, 0, 0));
	return clickToOpen(message, row, outputPad);
};

export default function (pi: ExtensionAPI) {
	pi.registerMessageRenderer(FOLD_TYPE, renderFold);
	if (!process.env.PI_CONTEXT_CHILD || process.env.PI_CONTEXT_CHECKPOINT_NUDGE !== "off") nudge(pi);

	pi.registerTool({
		name: "checkpoint",
		label: "Checkpoint",
		executionMode: "sequential",
		description:
			"mark: remember this point and return its id (call alone, optional name). rewind (call alone): fold everything after `target` (a mark, default the latest, a tool call: `-N` for the Nth call back, `<tool>#<n>` for the nth call of that tool back, `call:<id>` for an exact call, or a built-in: `user` for the last user message, `turn` for the previous exchange, `fork:<name>` for the start of a fork) into `summary` (mode summary) or the raw tool results (mode raw). User messages and the text of replies already sent stay. Later marks and earlier folds inside that region are removed too. The summary must cover the marks and replaces earlier folds in the region, so it must keep their outcomes. The transcript tool still shows them. A raw fold keeps earlier folds' text. Rewinds in place on the same branch, unlike /tree.",
		parameters: Type.Object({
			action: Type.Union([Type.Literal("mark"), Type.Literal("rewind")]),
			name: Type.Optional(Type.String({ pattern: "^[A-Za-z0-9_.-]{1,40}$" })),
			target: Type.Optional(Type.String()),
			mode: Type.Optional(Type.Union([Type.Literal("summary"), Type.Literal("raw")])),
			summary: Type.Optional(Type.String()),
		}),
		async execute(toolCallId, params, _signal, _onUpdate, ctx) {
			recordMainTools(ctx, toolCallId);
			const entries = projectedOf(ctx.sessionManager) as unknown as Projected[];
			const visible = visibleMarks(entries).map((mark) => mark.name);
			const reply = (message: string, details: Details) => ({ content: [{ type: "text" as const, text: message }], details });
			if (params.action === "mark") {
				let counter = (branchOf(ctx.sessionManager) as Entry[]).filter((entry) => isCheckpointResult(entry.message, "mark")).length + 1;
				while (!params.name && visible.includes(`m${counter}`)) counter += 1;
				const name = params.name ?? `m${counter}`;
				if (RESERVED_NAMES.includes(name)) throw new Error(`checkpoint name "${name}" is reserved for a built-in target`);
				if (visible.includes(name)) throw new Error(`checkpoint "${name}" exists`);
				return reply(`checkpoint "${name}" marked (marks: ${[...visible, name].join(", ")})`, { action: "mark", name });
			}
			const target = params.target ?? visible.at(-1);
			const kept = target === undefined ? undefined : start(entries, target);
			if (!target || kept === undefined) {
				const visibleCalls = recentCalls(entries);
				const calls = visibleCalls
					.slice(0, RECENT_CALLS)
					.map((call, index) => `-${index + 1} call:${call.callId} ${call.name} ${JSON.stringify(call.args)}`);
				const marks = visible.length ? `a mark (${visible.join(", ")})` : "a mark (none yet)";
				const reason = target && RESERVED_NAMES.includes(target) ? " (no user message)" : "";
				throw new Error(
					`${target ? `unknown checkpoint "${target}"${reason}` : "no marks to rewind to"}. Target ${[marks, ...builtIns(entries)].join(", ")}, -N for the Nth tool call back, <tool>#<n> for the nth call of that tool back, or call:<id> for an exact call (only ${visibleCalls.length} ${visibleCalls.length === 1 ? "call" : "calls"} visible).${calls.length ? `\nRecent calls:\n${calls.join("\n")}` : ""}`,
				);
			}
			const mode = params.mode ?? "summary";
			if (mode === "summary" && !params.summary) throw new Error("rewind in summary mode needs a summary");
			if (mode === "summary") {
				const folded = textTokens(...foldRegion(entries, kept).filter((entry) => !callIds(entry.sourceEntry.message).includes(toolCallId)).flatMap((entry) => entry.messages.map((message) => message.content)));
				const summary = textTokens(params.summary);
				if (summary > folded + SUMMARY_SLACK_TOKENS)
					return reply(`rewinding to "${target}" in raw mode: the summary has ~${summary} tokens, more than ${SUMMARY_SLACK_TOKENS} over the ~${folded} tokens of the steps it folds.`, { action: "rewind", target, mode: "raw" });
			}
			return reply(`rewinding to "${target}"`, { action: "rewind", target, mode, summary: params.summary });
		},
	});

	pi.on("turn_end", (event, ctx) => {
		const results = event.toolResults as unknown as Message[];
		const index = results.findIndex((result) => isCheckpointResult(result, "rewind") && !result.isError);
		if (index < 0) return;
		const { target: targetName, mode, summary } = results[index].details ?? {};
		const entries = projectedOf(ctx.sessionManager) as unknown as Projected[];
		const kept = targetName ? start(entries, targetName) : undefined;
		const resultEntryId = entries.find((entry) => entry.sourceEntry.message?.toolCallId === results[index].toolCallId)?.sourceEntry.id;
		if (kept === undefined || kept < 0 || !resultEntryId) return;
		const region = foldRegion(entries, kept);
		const regionIds = region.map((entry) => entry.sourceEntry.id);
		const removed = visibleMarks(entries).filter((mark) => regionIds.includes(mark.resultEntryId)).map((mark) => mark.name);
		const turnIds = [event.messageEntryId, ...event.toolResultEntryIds];
		const inResult = readLimits().shape === "result";
		const folded = region.filter((entry) => !(inResult ? turnIds : [resultEntryId]).includes(entry.sourceEntry.id)).flatMap((entry) => entry.messages);
		const content = mode === "raw" ? rawResults(folded) : (summary ?? "");
		const removedMarks = removed.length ? `\n\nMarks removed with them: ${removed.join(", ")}.` : "";
		const keptIds = inResult ? turnIds : [];
		const replaced = region.filter((entry) => !keptIds.includes(entry.sourceEntry.id)).map((entry) => [entry.sourceEntry.id, sentText(entry)] as const);
		const sentNote = replaced.some(([, sent]) => sent) ? " Your replies kept from those steps were already sent to the user." : "";
		const foldText = `[checkpoint ${mode} to "${targetName}"] The steps since ${since(entries, targetName ?? "")} were run, then removed from your context.${sentNote} Their outcome:\n${content}${removedMarks}\n\n${KEEP_USING_CHECKPOINTS}`;
		const edit = (targetId: string, replacement: { content: { type: "text"; text: string }[] } | null) => ({ type: "context_edit" as const, targetId, replacement });
		const turnBlocks = entries.find((entry) => entry.sourceEntry.id === event.messageEntryId)?.sourceEntry.message?.content;
		const isSummarized = (block: Block) => block.id === results[index].toolCallId && (block.arguments as Details | undefined)?.summary !== undefined;
		const unsummarized = inResult && mode === "raw" && Array.isArray(turnBlocks) && turnBlocks.some(isSummarized)
			? [edit(event.messageEntryId, { content: turnBlocks.map((block) => (isSummarized(block) ? { ...block, arguments: { ...(block.arguments as Details), summary: undefined } } : block)) as { type: "text"; text: string }[] })]
			: [];
		return {
			entries: [
				...event.entries,
				...replaced.map(([id, sent]) => edit(id, sent ? { content: [{ type: "text", text: sent }] } : null)),
				...unsummarized,
				inResult
					? edit(resultEntryId, { content: [{ type: "text", text: foldText }] })
					: { type: "custom_message" as const, customType: FOLD_TYPE, content: foldText, display: true },
			],
		};
	});
}
