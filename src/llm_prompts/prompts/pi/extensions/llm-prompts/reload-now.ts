// Adds the reload_now tool, which reloads the session after this turn and then continues the task.
// Commands: /reload-now (internal: reload_now sends it, since only a command handler can reload)
// Env: PI_CONTEXT_CHILD (set in a delegate, which cannot reload)
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { Type } from "typebox";
import { sendContinue } from "../pi-context/continue.ts";
import { forkRegistry, thousands } from "../pi-context/registry.ts";

export const CONTINUE_MESSAGE = "Reload finished. Continue the task. If nothing is open, end the turn with no reply text.";
const MANAGED_MESSAGE = "A delegate cannot reload. Report the change to your lead instead.";
const RESUMES = Symbol.for("llm-prompts.reload-now");

const resumes = ((globalThis as any)[RESUMES] ??= new Map<string, () => void>()) as Map<string, () => void>;

export default function (pi: ExtensionAPI) {
	let requested = false;
	let warnedForks = "";

	pi.on("session_start", (event, ctx) => {
		if (event.reason === "reload") resumes.set(ctx.sessionManager.getSessionId(), () => sendContinue(pi, CONTINUE_MESSAGE));
	});

	pi.on("agent_settled", (event) => {
		const wanted = requested;
		requested = false;
		if (!wanted || event.aborted) return;
		pi.sendUserMessage("/reload-now", { expandPromptTemplates: true });
	});

	pi.registerTool({
		name: "reload_now",
		label: "Reload now",
		description:
			"Reload extensions, skills, prompts, themes and context files after this turn, then continue the task. Call it alone, as your last action.",
		promptSnippet: "Reload extensions, skills and context files after this turn, then continue",
		parameters: Type.Object({}),
		async execute() {
			if (process.env.PI_CONTEXT_CHILD) throw new Error(MANAGED_MESSAGE);
			const forks = forkRegistry()?.live() ?? [];
			const names = forks.map((run) => run.name).join(", ");
			if (names && names !== warnedForks) {
				warnedForks = names;
				const tokens = forks.reduce((sum, run) => sum + (run.context ?? 0), 0);
				throw new Error(`background forks ${names} are still running. A reload ends them. Each one resumes, and where the reload changed its tools, rules or context files, it re-writes its prompt cache (~${thousands(tokens)} tokens in all). Call reload_now again to reload anyway.`);
			}
			warnedForks = "";
			requested = true;
			return {
				content: [{ type: "text", text: "Reload requested. Pi reloads after this turn, then sends a message to continue." }],
				details: {},
				terminate: true,
			};
		},
	});

	pi.registerCommand("reload-now", {
		description: "Internal: run by the reload_now tool",
		handler: async (_args, ctx) => {
			if (process.env.PI_CONTEXT_CHILD) {
				ctx.ui.notify(MANAGED_MESSAGE, "error");
				return;
			}
			if (!ctx.isIdle()) {
				requested = true;
				return;
			}
			const id = ctx.sessionManager.getSessionId();
			resumes.delete(id);
			await ctx.reload();
			resumes.get(id)?.();
			resumes.delete(id);
		},
	});
}
