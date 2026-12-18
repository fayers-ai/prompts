// Builds the chat digest that compact_now appends to its summary: the user and assistant text since the last compaction, capped at DIGEST_TOKENS, oldest dropped first. No config or env vars.
import { bytesToTokens, utf8Bytes } from "../tokens.ts";

export const DIGEST_TOKENS = 4000;
export const DIGEST_HEADING = "## Earlier chat (text only)";

type Entry = { id: string; type: string; message?: { role?: string; content?: unknown } };

const textOf = (content: unknown): string => {
	if (typeof content === "string") return content;
	if (!Array.isArray(content)) return "";
	return content
		.filter((part): part is { type: "text"; text: string } => part?.type === "text" && typeof part.text === "string")
		.map((part) => part.text)
		.join("");
};

/** The user and assistant text of the entries before `keptId`, back to the last compaction, newest kept within the token cap. Empty when there is none. */
export const chatDigest = (entries: Entry[], keptId: string, maxTokens = DIGEST_TOKENS): string => {
	const end = entries.findIndex((entry) => entry.id === keptId);
	const before = end < 0 ? entries : entries.slice(0, end);
	const start = before.map((entry) => entry.type).lastIndexOf("compaction");
	const lines: string[] = [];
	let budget = maxTokens;
	for (const entry of before.slice(start + 1).reverse()) {
		const role = entry.message?.role;
		if (entry.type !== "message" || (role !== "user" && role !== "assistant")) continue;
		const text = textOf(entry.message?.content).trim();
		if (!text) continue;
		const line = `${role}: ${text}`;
		const cost = bytesToTokens(utf8Bytes(line));
		if (cost > budget) break;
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
