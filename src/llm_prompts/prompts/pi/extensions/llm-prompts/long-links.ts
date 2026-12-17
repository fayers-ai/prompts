// Shows each markdown link or URL too long for the terminal to open as its label and the path of a file holding the URL, in chat, ask_user dialogs, custom messages and summaries.
import { createHash } from "node:crypto";
import fs from "node:fs";
import { join } from "node:path";
import { getAgentDir, type ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { shortenLongLinks } from "../core/links/long-links.js";

const urlFiles = new Map<string, string>();

function urlFile(url: string): string {
	const known = urlFiles.get(url);
	if (known) return known;
	const dir = join(getAgentDir(), "long-links");
	const file = join(dir, `${createHash("sha256").update(url).digest("hex").slice(0, 12)}.url`);
	fs.mkdirSync(dir, { recursive: true, mode: 0o700 });
	try {
		fs.writeFileSync(file, url, { mode: 0o600, flag: "wx" });
	} catch (error) {
		if ((error as NodeJS.ErrnoException).code !== "EEXIST") throw error;
	}
	urlFiles.set(url, file);
	return file;
}

function savedUrlFile(url: string): string | undefined {
	try {
		return urlFile(url);
	} catch {
		return undefined;
	}
}

export const MESSAGE_TYPES = ["user", "assistant", "assistant-thinking", "custom", "summary"] as const;
const ASK_USER_TEXT_FIELDS = new Set(["question", "context", "description"]);

function shortenAskUserText(value: Record<string, unknown> | unknown[]): void {
	for (const [key, item] of Object.entries(value)) {
		if (typeof item === "string" && ASK_USER_TEXT_FIELDS.has(key)) (value as Record<string, unknown>)[key] = shortenLongLinks(item, savedUrlFile);
		else if (item && typeof item === "object") shortenAskUserText(item as Record<string, unknown>);
	}
}

export default function (pi: ExtensionAPI) {
	pi.registerMarkdownTransformer((markdown, { isStreaming }) => shortenLongLinks(markdown, savedUrlFile, isStreaming), { messageTypes: MESSAGE_TYPES });
	pi.on("tool_call", (event) => {
		if (event.toolName === "ask_user") shortenAskUserText(event.input);
	});
}
