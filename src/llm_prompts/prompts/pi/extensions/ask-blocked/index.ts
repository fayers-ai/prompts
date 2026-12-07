// Reports the "question" blocked status for pi-ask-user dialogs, which open without a blocked option.
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

type AskInput = { question?: string; questions?: { question?: string }[] };

export default function (pi: ExtensionAPI) {
	let message: string | undefined;
	pi.on("session_start", (_event, ctx) => {
		if (ctx.mode !== "tui") return;
		const ui = ctx.ui as { custom: (factory: unknown, options?: Record<string, unknown>) => unknown };
		const custom = ui.custom.bind(ui);
		ui.custom = (factory, options) =>
			custom(factory, message === undefined || options?.blocked ? options : { ...options, blocked: { kind: "question", message } });
	});
	pi.on("tool_call", (event) => {
		if (event.toolName !== "ask_user") return;
		const input = event.input as AskInput;
		message = (input.questions?.[0]?.question ?? input.question ?? "").split("\n")[0];
	});
	pi.on("tool_result", (event) => {
		if (event.toolName === "ask_user") message = undefined;
	});
}
