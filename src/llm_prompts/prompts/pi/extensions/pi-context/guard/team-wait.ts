// Blocks a team coordinator from waiting by polling: sleep, a sleep command, waitUntil, or back-to-back fork_list calls.
// Registers tool_call and agent_start hooks for a team session. No commands, config or env vars of its own.

import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { SHADOW_TOOLS } from "../../codemode-error-header.ts";
import { WAIT_UNTIL } from "../../llm-prompts/codemode-wait-until.ts";

const END_TURN = "end your turn instead of polling, because each member's result arrives as a message";
const QUOTED_TEXT = /"(?:[^"\\]|\\.)*"|'[^']*'|`(?:[^`\\]|\\.)*`/g;
const SLEEP_COMMAND = /(?:^|[;&|(\n{]|\b(?:do|then|else)\b)\s*sleep\s+[\d$]/;
const SHELL_SLEEP = /\b(?:ba|z)?sh\s+-c\s+["']\s*sleep\s+[\d$]/;
const SLEEP_SCRIPT = /\b(?:tools\.sleep|waitUntil)\b/;

let lastTool = "";

/** Forget the previous call, at the start of a prompt or wake. */
export function resetTeamWait(): void {
	lastTool = "";
}

/** Block a team's wait polls, and reset the fork_list run when the agent starts. */
export function registerTeamWait(pi: ExtensionAPI): void {
	pi.on("agent_start", () => resetTeamWait());
	pi.on("tool_call", ({ toolName, input }) => teamWaitBlock(toolName, input as Record<string, unknown>));
}

/** The reason a team's call is a wait poll, or undefined. Tracks the previous call to catch a fork_list loop. */
export function teamWaitBlock(toolName: string, input: Record<string, unknown>): { block: true; reason: string } | undefined {
	const reason = reasonFor(toolName, input);
	return reason ? { block: true, reason } : undefined;
}

function reasonFor(toolName: string, input: Record<string, unknown>): string | undefined {
	const previous = lastTool;
	lastTool = toolName;
	const raw = typeof input.command === "string" ? input.command : typeof input.code === "string" ? input.code : "";
	const text = raw.replace(WAIT_UNTIL, "").replace(SHADOW_TOOLS, "").replace(QUOTED_TEXT, '""');
	if (toolName === "sleep") return `A team may not use sleep: ${END_TURN}`;
	if (toolName === "bash" && (SLEEP_COMMAND.test(text) || SHELL_SLEEP.test(raw))) return `A team may not wait with a sleep command: ${END_TURN}`;
	if (toolName === "codemode" && SLEEP_SCRIPT.test(text)) return `A team may not wait in a codemode script: ${END_TURN}`;
	if (toolName === "fork_list" && previous === "fork_list") return `A team may not poll fork_list: ${END_TURN}`;
	return undefined;
}
