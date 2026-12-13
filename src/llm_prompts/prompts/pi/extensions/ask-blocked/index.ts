// Reports the "question" blocked status for pi-ask-user dialogs, which open without a blocked option.
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

type AskInput = { question?: string; questions?: { question?: string }[] };
type Custom = (factory: unknown, options?: Record<string, unknown>) => unknown;
type CustomUi = { custom: Custom; [PATCH]?: Custom };

const PATCH = Symbol.for("llm-prompts.ask-blocked");

export default function (pi: ExtensionAPI) {
	let message: string | undefined;
	// Patch the ui that is live at the tool call too, so a ui rebound after session_start keeps the status.
	const patch = (ctx: { mode?: string; ui?: unknown }) => {
		if (ctx.mode !== "tui" || !ctx.ui) return;
		const ui = ctx.ui as CustomUi;
		if (ui.custom === ui[PATCH]) return;
		const custom = ui.custom.bind(ui);
		ui[PATCH] = ui.custom = (factory, options) =>
			custom(factory, message === undefined || options?.blocked ? options : { ...options, blocked: { kind: "question", message } });
	};
	pi.on("session_start", (_event, ctx) => patch(ctx));
	pi.on("tool_call", (event, ctx) => {
		if (event.toolName !== "ask_user") return;
		patch(ctx);
		const input = event.input as AskInput;
		message = (input.questions?.[0]?.question ?? input.question ?? "").split("\n")[0];
	});
	pi.on("tool_result", (event) => {
		if (event.toolName === "ask_user") message = undefined;
	});
}
