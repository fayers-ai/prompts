// Sends each pi-processes event to the model once, by dropping a legacy `ad-process:notification` copy whose `pi-processes:notification` copy holds the same event.
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

const TYPE = "pi-processes:notification";
const LEGACY_TYPE = "ad-process:notification";

type Message = { role: string; customType?: string; content?: unknown };
const contentOf = (message: Message) => JSON.stringify(message.content);

export default function (pi: ExtensionAPI) {
	pi.on("context", (event) => {
		const messages = event.messages as Message[];
		const sent = new Set(messages.filter((message) => message.role === "custom" && message.customType === TYPE).map(contentOf));
		const kept = messages.filter((message) => !(message.role === "custom" && message.customType === LEGACY_TYPE && sent.has(contentOf(message))));
		return kept.length === messages.length ? undefined : { messages: kept as typeof event.messages };
	});
}
