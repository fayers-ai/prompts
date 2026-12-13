// Asks a main session once for its reply when a turn that answers a user message is about to end with no reply text. A turn started by a fork result, a watch note or an extension's continue message may still end with no text.
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { textOf } from "../../core/value/index.js";

type Block = { type: string; text?: string };

const ASK = "The user's message has no reply yet. Write your reply to it now, in text. Keep it short.";

/** Registers the check on agent_before_settle. It skips a run another handler already continues and one not completed. */
export function registerUserReply(pi: ExtensionAPI): void {
	let queued = false;
	let answering = false;
	let replied = false;
	let asked = false;
	pi.on("input", (event) => {
		if (event.source === "extension") return;
		if (event.streamingBehavior) answering = true;
		else queued = true;
		replied = false;
		asked = false;
	});
	pi.on("before_agent_start", (event) => {
		if (event.messageType === "user" && queued) answering = true;
		queued = false;
	});
	pi.on("message_end", ({ message }) => {
		if (message.role === "assistant" && textOf(message.content as Block[]).trim()) replied = true;
	});
	pi.on("agent_before_settle", (event) => {
		if (!answering || event.continue) return;
		if (event.outcome !== "completed" || replied || asked) {
			answering = false;
			return;
		}
		asked = true;
		return { entries: [...event.entries, { type: "custom_message", customType: "user-reply", content: ASK, display: false }], continue: true };
	});
	pi.on("agent_settled", () => {
		answering = false;
		queued = false;
	});
}
