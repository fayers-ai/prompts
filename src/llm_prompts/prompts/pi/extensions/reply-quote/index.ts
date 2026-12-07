// Shows a one-line `>` quote of the user message an assistant reply answers, when an earlier run ended since that message. Display only: the session and model context are unchanged.
import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent";

const MAX_QUOTE_CHARS = 80;

type Entry = { type: string; id?: string; message?: { role: string; stopReason?: string; content?: unknown } };

function text(content: unknown): string {
	if (typeof content === "string") return content;
	if (!Array.isArray(content)) return "";
	return content.map((part) => (part?.type === "text" ? part.text : "")).join(" ");
}

function oneLine(raw: string): string {
	const line = raw.replace(/\s+/g, " ").trim();
	return line.length > MAX_QUOTE_CHARS ? `${line.slice(0, MAX_QUOTE_CHARS - 3).trimEnd()}...` : line;
}

/** The quote for a reply that follows `entries`: the latest user message, when a run ended after it. */
export function quoteAfter(entries: Entry[]): string | undefined {
	let runEnded = false;
	for (let i = entries.length - 1; i >= 0; i--) {
		const message = entries[i].type === "message" ? entries[i].message : undefined;
		if (message?.role === "assistant" && message.stopReason !== "toolUse") runEnded = true;
		if (message?.role !== "user") continue;
		const quote = oneLine(text(message.content));
		return runEnded && quote ? quote : undefined;
	}
	return undefined;
}

function firstText(content: unknown): string | undefined {
	if (!Array.isArray(content)) return undefined;
	return content.find((part) => part?.type === "text" && part.text.trim())?.text.trim();
}

export default function (pi: ExtensionAPI) {
	let session: ExtensionContext["sessionManager"] | undefined;
	const branch = () => (session?.getBranch() ?? []) as Entry[];
	let streaming: string | undefined;
	const byText = new Map<string, string | undefined>();
	const byId = new Map<string, string | undefined>();

	const remember = (ctx: ExtensionContext) => {
		session = ctx.sessionManager;
	};
	pi.on("session_start", (_event, ctx) => remember(ctx));
	pi.on("message_start", (event, ctx) => {
		remember(ctx);
		if (event.message.role === "assistant") streaming = quoteAfter(branch());
	});
	pi.on("message_end", (event, ctx) => {
		remember(ctx);
		if (event.message.role !== "assistant") return;
		const key = firstText(event.message.content);
		if (key) byText.set(key, quoteAfter(branch()));
		streaming = undefined;
	});

	const quoteFor = (messageId: string): string | undefined => {
		if (byId.has(messageId)) return byId.get(messageId);
		const entries = branch();
		const index = entries.findIndex((entry) => entry.id === messageId);
		const quote = index < 0 ? undefined : quoteAfter(entries.slice(0, index));
		byId.set(messageId, quote);
		return quote;
	};

	pi.registerMarkdownTransformer(
		(markdown, { isStreaming, messageId }) => {
			const quote = messageId ? quoteFor(messageId) : isStreaming ? streaming : byText.get(markdown.trim());
			return quote ? `> ${quote}\n\n${markdown}` : markdown;
		},
		{ messageTypes: ["assistant"] },
	);
}
