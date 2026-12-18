import type { ExtensionToolContext } from "@earendil-works/pi-coding-agent";
import { sessionWork } from "../../work.ts";

/** Fails when `key` names no ask in the top-level session's work list. A team's asks live in its lead's session, so a delegate is not checked. */
export function assertWorkAsk(ctx: ExtensionToolContext, key?: string) {
	if (key === undefined || process.env.PI_CONTEXT_CHILD) return;
	const rows = sessionWork(ctx);
	if (!rows.some((row) => row.key === key)) throw new Error(`unknown ask "${key}". Open asks: ${rows.filter((row) => row.status !== "done").map((row) => row.key).join(", ") || "none"}. Run work add with key "${key}" first, then fork again. If work add was refused, fix its reason (an ask with no tracker item, such as an investigation, sweep or retrospective, adds with type research or chore, and a small fix with type fix).`);
}
