// Tells the model in a hidden note at its next turn when its last reply had a semicolon, a banned word or a bare URL outside code, using the checks in prompt-lint.json.
// Config: prompt-lint.json in the pi agent directory, written by llm-prompts install
import fs from "node:fs";
import path from "node:path";
import { getAgentDir, type ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { replyChecks, replyNote } from "./core/reply-lint.js";
import { textOf } from "./core/value/index.js";

const ENTRY_TYPE = "reply-lint";

function loadChecks(): Record<string, RegExp> {
	try {
		return replyChecks(fs.readFileSync(path.join(getAgentDir(), "prompt-lint.json"), "utf8"));
	} catch {
		return {};
	}
}

export default function (pi: ExtensionAPI) {
	let pending: string | undefined;
	pi.on("message_end", (event) => {
		const message = event.message as { role: string; content?: { type: string; text?: string }[] };
		if (message.role !== "assistant" || !Array.isArray(message.content)) return;
		pending = replyNote(textOf(message.content), loadChecks());
	});
	pi.on("before_agent_start", () => {
		if (!pending) return;
		const content = pending;
		pending = undefined;
		return { message: { customType: ENTRY_TYPE, content, display: false } };
	});
}
