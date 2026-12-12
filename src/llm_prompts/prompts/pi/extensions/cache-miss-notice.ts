// Tells the model about a large prompt cache miss and its likely cause, by adding one line to the next tool result, or as a message at the next run start when the turn had no tool call.
// Config: pi-context/forks.json in the pi agent directory, written by llm-prompts install: `cacheMissTokens` from `cache_miss_tokens` under `[tuning]` in config.toml (the cache write and miss size that gets a notice, default 20000)
// Env: PI_CACHE_RETENTION (long means a one hour cache, otherwise five minutes), PI_CONTEXT_CHILD (a delegate's handshake, whose first request misses by design unless it resumes), PI_CONTEXT_FORK_MODE (resume for a delegate that continues its own session)
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { changedPrefixParts, foldsSystemMessages, FROZEN_SECTIONS, LISTING_SECTIONS } from "./prompt-cache-stabilizer.ts";
import { branchOf } from "./pi-context/branch.ts";
import { installedOr } from "./pi-context/installed.ts";

/** The cache-write and missed tokens that count as a miss. */
const MISS_TOKENS = 20_000;

type Usage = { input: number; cacheRead: number; cacheWrite: number; cost?: { input: number; cacheRead: number; cacheWrite: number } };
type Diagnostic = { details?: { transformations?: { type?: string }[] } };
type Request = { usage: Usage; timestamp: number; diagnostics?: Diagnostic[] };
type Entry = {
	type: string;
	timestamp?: string;
	kind?: string;
	usage?: Usage;
	customType?: string;
	thinkingLevel?: string;
	modelId?: string;
	replacement?: { content: { text?: string }[] | string } | null;
	message?: { role: string; usage?: Usage; timestamp?: number };
};

const PREFIX_NAMES: Record<string, string> = { system: "system prompt", tools: "tool list" };

/** A request message as JSON, with string content as one text block and without the cache markers that move to the newest message on each request. */
const stableJson = (message: { content?: unknown }) => {
	const blocks = typeof message.content === "string" ? [{ type: "text", text: message.content }] : message.content;
	if (!Array.isArray(blocks)) return JSON.stringify(message);
	const unmarked = blocks.filter((block) => !(block && typeof block === "object" && "cachePoint" in block)).map((block) => (block && typeof block === "object" ? { ...block, cache_control: undefined } : block));
	return JSON.stringify({ ...message, content: unmarked });
};

/** The first message of the previous request that the current request changed or dropped, as a cause. */
function changedMessage(previous: string[], current: string[], roles: string[]): string | undefined {
	const index = previous.findIndex((message, i) => message !== current[i]);
	if (index < 0) return;
	return index < current.length ? `a change to request message ${index + 1} (${roles[index]})` : `request message ${index + 1} being dropped`;
}

const cacheTtlMs = () => (process.env.PI_CACHE_RETENTION === "long" ? 60 : 5) * 60_000;

const asRequest = (entry: Entry): Request | undefined => {
	if (entry.type === "usage" && entry.kind === "cache_warm" && entry.usage) return { usage: entry.usage, timestamp: Date.parse(entry.timestamp ?? "") };
	if (entry.type === "message" && entry.message?.role === "assistant" && entry.message.usage) return { usage: entry.message.usage, timestamp: entry.message.timestamp ?? Number.NaN };
};

// on a model that folds system messages, the stabilizer drops frozen sections and listing removals from the request, so only the rest can change it
function systemCause(message: { sections?: Record<string, unknown>; content?: unknown[]; toolsAdded?: unknown[]; toolsRemoved?: unknown[] }, frozen: boolean): string | undefined {
	const dropped = (name: string, text: unknown) => frozen && (text === null ? LISTING_SECTIONS : FROZEN_SECTIONS).has(name);
	const changed = Object.entries(message.sections ?? {}).flatMap(([name, text]) => (dropped(name, text) ? [] : [name]));
	if (message.content?.length) changed.push("content");
	if (message.toolsAdded?.length || message.toolsRemoved?.length) changed.push("tools");
	const names = [...new Set(changed)];
	return names.length > 0 ? `a system prompt change to ${names.join(" and ")}` : undefined;
}

const entryCause = (entry: Entry, frozen: boolean): string | undefined => {
	if (entry.type === "thinking_level_change") return `a thinking level change to ${entry.thinkingLevel}`;
	if (entry.type === "model_change") return `a model change to ${entry.modelId}`;
	if (entry.type === "compaction" || entry.type === "branch_summary") return "a compaction";
	if (entry.type === "custom" && entry.customType === "context-fold") return "a context fold";
	if (entry.type === "custom_message" && entry.customType === "checkpoint-fold") return "a checkpoint rewind";
	if (entry.type === "context_edit" && Array.isArray(entry.replacement?.content) && entry.replacement.content[0]?.text?.startsWith("[checkpoint ")) return "a checkpoint rewind";
	if (entry.type === "message" && entry.message?.role === "system") return systemCause(entry.message as Parameters<typeof systemCause>[0], frozen);
};

function findMiss(entries: Entry[], current: Request, prefixChanges: string[] = [], messageChange?: string, frozen = false): string | undefined {
	const start = entries.map((entry) => Boolean(asRequest(entry))).lastIndexOf(true);
	if (start < 0) return;
	const prev = asRequest(entries[start])!;
	const { usage } = current;
	const missed = Math.min(prev.usage.input + prev.usage.cacheRead + prev.usage.cacheWrite, usage.input + usage.cacheRead + usage.cacheWrite) - usage.cacheRead;
	const missTokens = installedOr("cacheMissTokens", MISS_TOKENS);
	if (usage.cacheWrite < missTokens || missed < missTokens) return;
	const gap = current.timestamp - prev.timestamp;
	const idle = gap > cacheTtlMs() ? `a ${Math.round(gap / 60_000)} min idle gap` : undefined;
	const cause =
		(usage.cacheRead === 0 ? idle : undefined) ??
		entries.slice(start + 1).map((entry) => entryCause(entry, frozen)).filter(Boolean).at(-1) ??
		(prefixChanges.length > 0 ? `a ${prefixChanges.map((part) => PREFIX_NAMES[part] ?? part).join(" and ")} change` : undefined) ??
		messageChange ??
		idle ??
		(current.diagnostics?.some((d) => d.details?.transformations?.some((t) => t.type === "thinking_dropped")) ? "a provider thinking block drop" : undefined) ??
		"cause unknown";
	const paid = usage.input + usage.cacheWrite;
	const cost = usage.cost && paid > 0 && usage.cacheRead > 0 ? missed * Math.max(0, (usage.cost.input + usage.cost.cacheWrite) / paid - usage.cost.cacheRead / usage.cacheRead) : undefined;
	const price = cost === undefined ? "" : ` (~$${cost.toFixed(2)})`;
	return `[cache] miss: ${Math.round(missed / 1000)}k re-written${price} after ${cause}. If an extension or your own action caused it, fix that.`;
}

export default function (pi: ExtensionAPI) {
	let previousPrefix: Record<string, string> = {};
	let prefixChanges: string[] = [];
	let previousMessages: string[] = [];
	let messageChange: string | undefined;
	let skipNext = Boolean(process.env.PI_CONTEXT_CHILD) && process.env.PI_CONTEXT_FORK_MODE !== "resume";
	let pending: string | undefined;
	pi.on("before_provider_request", (event) => {
		const { current, changed } = changedPrefixParts(previousPrefix, event.payload as never);
		if (Object.keys(current).length === 0) return;
		previousPrefix = current;
		prefixChanges = changed;
		const messages = ((event.payload as { messages?: { role?: string; content?: unknown }[] }).messages ?? []) as { role?: string; content?: unknown }[];
		const json = messages.map(stableJson);
		messageChange = changedMessage(previousMessages, json, messages.map((message) => message.role ?? "unknown"));
		previousMessages = json;
	});
	pi.on("message_end", (event, ctx) => {
		const message = event.message as { role: string; usage?: Usage; timestamp?: number; diagnostics?: Diagnostic[] };
		if (message.role !== "assistant" || !message.usage) return;
		if (skipNext) return void (skipNext = false);
		pending = findMiss(branchOf(ctx.sessionManager) as Entry[], { usage: message.usage, timestamp: message.timestamp ?? Date.now(), diagnostics: message.diagnostics }, prefixChanges, messageChange, foldsSystemMessages(ctx.model)) ?? pending;
	});
	pi.on("before_agent_start", () => {
		if (!pending) return;
		const content = pending;
		pending = undefined;
		return { message: { customType: "cache-miss-notice", content, display: false } };
	});
	pi.on("tool_result", (event) => {
		if (event.parentToolCallId || !pending) return;
		const text = pending;
		pending = undefined;
		return { content: [...event.content, { type: "text" as const, text }], structuredContent: event.structuredContent };
	});
}
