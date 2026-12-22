// Warns, never blocks, when a fork, fork_resume or fork_steer prompt is a step recipe.
// The note is added to the tool result, as no hook adds text before a fork starts without blocking it.
// Config: none. Env: none.
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { RECIPE_NOTE, isStepRecipe } from "./recipe.js";

const FORK_TOOLS = new Set(["fork", "fork_resume", "fork_steer"]);

export default function (pi: ExtensionAPI) {
	pi.on("tool_result", (event) => {
		if (!FORK_TOOLS.has(event.toolName)) return undefined;
		const input = (event.input ?? {}) as { task?: unknown; message?: unknown };
		const opts = { fresh: event.toolName === "fork" };
		if (!isStepRecipe(input.task, opts) && !isStepRecipe(input.message, opts)) return undefined;
		return { content: [...event.content, { type: "text" as const, text: RECIPE_NOTE }] };
	});
}
