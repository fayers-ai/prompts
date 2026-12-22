// Builds the chat digest that compact_now appends to its summary, or that follows a pi compaction as a hidden message: the user and assistant text since the last compaction, plus the digest message that compaction sent, capped at DIGEST_TOKENS, oldest dropped first. No config or env vars.
import { bytesPerToken, bytesToTokens, utf8Bytes } from "../tokens.ts";

export const DIGEST_TOKENS = 4000;
export const DIGEST_HEADING = "## Earlier chat (text only)";
/** The line under the heading of a digest sent after pi's own compaction, where it follows the kept messages. */
export const DIGEST_NOTE = "This text comes from before the kept messages above.";
/** customType of the hidden message that carries the digest after a compaction whose summary has none. */
export const DIGEST_TYPE = "chat-digest";

type Entry = { id: string; type: string; firstKeptEntryId?: string; customType?: string; content?: unknown; message?: { role?: string; content?: unknown } };

const textOf = (content: unknown): string => {
	if (typeof content === "string") return content;
	if (!Array.isArray(content)) return "";
	return content
		.filter((part): part is { type: "text"; text: string } => part?.type === "text" && typeof part.text === "string")
		.map((part) => part.text)
		.join("");
};

/** The text a digest keeps of one entry: a chat message with its role, or the body of an earlier digest message. Empty for any other entry. */
const lineOf = (entry: Entry): string => {
	if (entry.type === "custom_message" && entry.customType === DIGEST_TYPE) return textOf(entry.content).replace(DIGEST_HEADING, "").replace(DIGEST_NOTE, "").trim();
	const role = entry.message?.role;
	if (entry.type !== "message" || (role !== "user" && role !== "assistant")) return "";
	const text = textOf(entry.message?.content).trim();
	return text ? `${role}: ${text}` : "";
};

/** The newest part of `line` that fits `tokens`. */
const tail = (line: string, tokens: number): string => {
	let text = line.slice(-Math.floor(tokens * bytesPerToken()));
	while (text && bytesToTokens(utf8Bytes(text)) > tokens) text = text.slice(1 + (text.length >> 3));
	return text;
};

/** The user and assistant text of the entries before `keptId`, back to the first entry the last compaction kept, newest kept within the token cap. Empty when there is none. */
export const chatDigest = (entries: Entry[], keptId: string, maxTokens = DIGEST_TOKENS): string => {
	const found = entries.findIndex((entry) => entry.id === keptId);
	const end = found < 0 ? entries.length : found;
	const last = entries.map((entry) => entry.type === "compaction" && entry.firstKeptEntryId !== keptId).lastIndexOf(true);
	const kept = last < 0 ? -1 : entries.findIndex((entry) => entry.id === entries[last]?.firstKeptEntryId);
	const start = kept >= 0 && kept < last ? kept - 1 : last;
	const isDigest = (entry: Entry) => entry.type === "custom_message" && entry.customType === DIGEST_TYPE;
	const range = [...entries.slice(start + 1, end), ...(last >= end ? entries.slice(last + 1).filter(isDigest) : [])];
	const before = [...range.filter(isDigest), ...range.filter((entry) => !isDigest(entry))];
	const lines: string[] = [];
	let budget = maxTokens;
	for (const entry of before.reverse()) {
		const line = lineOf(entry);
		if (!line) continue;
		const cost = bytesToTokens(utf8Bytes(line));
		if (cost > budget) {
			const part = tail(line, budget);
			if (part) lines.push(part);
			break;
		}
		budget -= cost;
		lines.push(line);
	}
	return lines.length ? `${DIGEST_HEADING}\n\n${lines.reverse().join("\n\n")}` : "";
};

/** The summary followed by the chat digest, or the summary alone when there is no chat text. */
export const withDigest = (summary: string, entries: Entry[], keptId: string): string => {
	const digest = chatDigest(entries, keptId);
	return digest ? `${summary}\n\n${digest}` : summary;
};
