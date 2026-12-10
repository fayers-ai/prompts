// Tracks which text the model can see in its context: findSeen searches the projected branch, giveOnce sends the text only when it is not there.
import { projectedOf } from "../branch.ts";

type Manager = Parameters<typeof projectedOf>[0];

const ROLES = new Set(["user", "assistant", "toolResult", "custom"]);
const lf = (text: string) => text.replace(/\r\n/g, "\n");

function textParts(content: unknown): string[] {
	if (typeof content === "string") return [content];
	if (!Array.isArray(content)) return [];
	return content.flatMap((part) => (part?.type === "text" && typeof part.text === "string" ? [part.text] : []));
}

/** The id of the first entry whose model-visible text holds `text`, ignoring line-ending and edge whitespace differences. */
export function findSeen(manager: Manager, text: string): string | undefined {
	const needle = lf(text).trim();
	if (!needle) return undefined;
	for (const { sourceEntry, messages } of projectedOf(manager)) {
		for (const message of messages) {
			if (ROLES.has(message.role) && textParts((message as { content?: unknown }).content).some((part) => lf(part).includes(needle))) return sourceEntry.id;
		}
	}
	return undefined;
}

/** `text` when the model has not seen `match` (default `text`), else the pointer to the entry that holds it. */
export function giveOnce(manager: Manager, { text, match = text, pointer }: { text: string; match?: string; pointer: (id: string) => string }): string {
	const id = findSeen(manager, match);
	return id === undefined ? text : pointer(id);
}
