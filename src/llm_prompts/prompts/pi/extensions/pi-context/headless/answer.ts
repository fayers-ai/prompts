// Asks a main session with no UI for its answer once per prompt, when its last message holds no words, such as only an emoji.
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { registryOf } from "../registry.ts";

type Block = { type: string; text?: string };

/** True when the text holds no letter or digit outside a keycap emoji. */
const wordless = (text: string) => !/[\p{L}\p{N}]/u.test(text.replace(/[0-9#*]\ufe0f?\u20e3/gu, ""));

const ASK = "This run has no UI, so your last message is its whole output. Write the final answer now, with the task's full result, in text.";

/** Registers the check on agent_before_settle. It skips a run another handler already continues, one with live forks, and one not completed. */
export function registerHeadlessAnswer(pi: ExtensionAPI): void {
	let last = "";
	let asked = false;
	pi.on("message_end", ({ message }) => {
		if (message.role !== "assistant") return;
		last = (message.content as Block[]).flatMap((block) => (block.type === "text" && block.text ? [block.text] : [])).join("\n");
	});
	pi.on("agent_before_settle", (event, ctx) => {
		if (ctx.hasUI || asked || event.continue || event.outcome !== "completed" || registryOf().live().length || !wordless(last)) return;
		asked = true;
		return { entries: [...event.entries, { type: "custom_message", customType: "headless-answer", content: ASK, display: false }], continue: true };
	});
	pi.on("input", () => {
		asked = false;
	});
}
