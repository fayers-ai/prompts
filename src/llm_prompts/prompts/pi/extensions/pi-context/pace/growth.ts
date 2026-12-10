// Measures context growth since an anchor entry on the session branch: the text a checkpoint rewind folds after it, less the sent replies a fold keeps, plus the results of calls whose entries have not landed yet.
import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent";
import { projectedOf } from "../branch.ts";
import { bytesToTokens, utf8Bytes } from "../tokens.ts";

export type Block = { type: string; id?: string; name?: string; text?: string; arguments?: unknown };
export type Details = { action?: "mark" | "rewind"; name?: string; target?: string; mode?: "summary" | "raw"; summary?: string };
export type Message = { role: string; content?: string | Block[]; toolCallId?: string; toolName?: string; isError?: boolean; details?: Details; customType?: string; nestedCalls?: unknown };
export type Entry = { id: string; type: string; message?: Message; timestamp?: string };
type NestedCall = { name: string; status?: string };

/** A tool result's nested calls, which pi records as `{ calls, complete }`. */
export const nestedCallsOf = ({ nestedCalls }: Message): NestedCall[] => {
	const calls = (nestedCalls as { calls?: unknown } | undefined)?.calls;
	return Array.isArray(calls) ? calls : [];
};
export type Projected = { sourceEntry: Entry; messages: Message[] };

export const DEFAULT_GROWTH_TOKENS = 25_000;
/** The custom message type of fork results and wake notes, which a fold keeps in place. */
export const RESULTS_TYPE = "pi-context-results";

const contentBytes = (content: Message["content"]): number =>
	typeof content === "string"
		? utf8Bytes(content)
		: (content ?? []).reduce((sum, block) => sum + (block.type === "text" ? utf8Bytes(block.text ?? "") : block.type === "toolCall" ? utf8Bytes(JSON.stringify(block.arguments ?? {})) : 0), 0);
export const textTokens = (...contents: Message["content"][]) => bytesToTokens(contents.reduce((sum, content) => sum + contentBytes(content), 0));

/** The entries a rewind to the entry at `kept` folds: the visible assistant turns, tool results and custom messages after it, except fork results. */
export const foldRegion = (entries: Projected[], kept: number) =>
	entries
		.slice(kept + 1)
		.filter((entry) => entry.messages.length > 0 && (entry.sourceEntry.type === "message" || entry.sourceEntry.type === "custom_message"))
		.filter((entry) => (entry.sourceEntry.type === "custom_message" ? entry.messages[0].customType !== RESULTS_TYPE : ["assistant", "toolResult"].includes(entry.sourceEntry.message?.role ?? "")));

/** The marker earlier folds put before kept replies, which the model then copied into new replies. */
const SENT_MARKER = "[already sent to the user] ";

/** The text an assistant entry already showed the user, which a fold keeps unmarked, as the fold message says it was sent. */
export const sentText = (entry: Projected): string => {
	const [message] = entry.messages;
	if (message?.role !== "assistant" || !Array.isArray(message.content)) return "";
	const sent = message.content.flatMap((block) => (block.type === "text" && block.text?.trim() ? [block.text] : [])).join("\n");
	return sent.startsWith(SENT_MARKER) ? sent.slice(SENT_MARKER.length) : sent;
};

/** Measures growth since the last branch entry `isAnchor` matches, else since the leaf at session start or tree navigation. Results of calls still running, and of a codemode script's calls until its own result lands, count as they end. A nested result whose top-level call's result already landed, such as a delegate's call forwarded under a finished fork call, does not count, unless a new top-level call reuses that id. */
export function growthTracker(pi: ExtensionAPI, isAnchor: (entry: Entry) => boolean) {
	let start: string | null | undefined;
	const inFlight = new Map<string, number>();
	const landed = new Set<string>();
	const parents = new Map<string, string>();
	const begin = (_event: unknown, ctx: ExtensionContext) => {
		start = ctx.sessionManager.getLeafId?.();
		inFlight.clear();
		landed.clear();
		parents.clear();
	};
	const rootOf = (id: string): string => {
		const parent = parents.get(id);
		return parent === undefined ? id : rootOf(parent);
	};
	const recordParent = ({ toolCallId, parentToolCallId }: { toolCallId: string; parentToolCallId?: string }) => void (parentToolCallId && parents.set(toolCallId, parentToolCallId));
	pi.on("session_start", begin);
	pi.on("session_tree", begin);
	pi.on("tool_execution_start", (event) => {
		recordParent(event);
		if (!event.parentToolCallId) landed.delete(event.toolCallId);
	});
	pi.on("tool_execution_end", (event) => {
		recordParent(event);
		const key = rootOf(event.toolCallId);
		if (landed.has(key)) return;
		inFlight.set(key, (inFlight.get(key) ?? 0) + textTokens((event.result as { content?: Message["content"] } | undefined)?.content));
	});
	pi.on("message_end", ({ message }) => {
		if (message.role !== "toolResult") return;
		inFlight.delete(message.toolCallId);
		landed.add(message.toolCallId);
	});
	return (ctx: ExtensionContext) => {
		const entries = projectedOf(ctx.sessionManager) as unknown as Projected[];
		const found = entries.reduce((last, entry, index) => (isAnchor(entry.sourceEntry) ? index : last), -1);
		const index = found >= 0 ? found : entries.findIndex((entry) => entry.sourceEntry.id === start);
		const region = foldRegion(entries, index);
		const tokens = textTokens(...region.flatMap((entry) => entry.messages.map((message) => message.content))) - textTokens(...region.map(sentText)) + [...inFlight.values()].reduce((sum, value) => sum + value, 0);
		return { entries, index, anchor: entries[index]?.sourceEntry.id, tokens };
	};
}
