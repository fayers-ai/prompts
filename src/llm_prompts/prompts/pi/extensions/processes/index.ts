// Sends each pi-processes event to the model once, by dropping a legacy `ad-process:notification` copy whose `pi-processes:notification` copy holds the same event, and shows a routine event (a log match or a clean exit) as one dim line in the chat, leaving a failure or kill in pi's full view.
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { Text } from "@earendil-works/pi-tui";

const TYPE = "pi-processes:notification";
const LEGACY_TYPE = "ad-process:notification";

const ROUTINE_KINDS = new Set(["log_match", "log_match_suppressed", "success"]);

type Details = { kind: string; processName: string; summary?: string };
type Message = { role: string; customType?: string; content?: unknown };
const contentOf = (message: Message) => JSON.stringify(message.content);

export default function (pi: ExtensionAPI) {
	// Registered before pi-processes loads, so pi uses this renderer for the type. Returning undefined draws pi's default box with the full content.
	pi.registerMessageRenderer<Details>(TYPE, ({ details }, { outputPad }, theme) =>
		details && ROUTINE_KINDS.has(details.kind) ? new Text(theme.fg("dim", details.summary ?? `Process "${details.processName}" ${details.kind}`), outputPad, 0) : undefined,
	);
	pi.on("context", (event) => {
		const messages = event.messages as Message[];
		const sent = new Set(messages.filter((message) => message.role === "custom" && message.customType === TYPE).map(contentOf));
		const kept = messages.filter((message) => !(message.role === "custom" && message.customType === LEGACY_TYPE && sent.has(contentOf(message))));
		return kept.length === messages.length ? undefined : { messages: kept as typeof event.messages };
	});
}
