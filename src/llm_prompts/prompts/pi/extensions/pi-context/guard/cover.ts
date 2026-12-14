import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { inputStrings, pathWords } from "./inline.ts";

const COVERING = ["fork", "fork_resume", "fork_steer"];

const targetsOf = (toolName: string, input: unknown) =>
	inputStrings(input).flatMap((value) => [...pathWords(value), ...(toolName !== "bash" && value.length < 80 ? [value] : [])]);

/** Records the targets of inline work calls, and the ids of fork calls whose input names none of them. A covering fork call forgets the targets. */
export function coverTracker(pi: ExtensionAPI, isWork: (toolName: string) => boolean) {
	const worked = new Set<string>();
	const uncovering = new Set<string>();
	pi.on("tool_call", ({ toolName, toolCallId, input }) => {
		if (isWork(toolName)) return void targetsOf(toolName, input).forEach((target) => void worked.add(target));
		if (!COVERING.includes(toolName)) return;
		const text = inputStrings(input).join("\n");
		if (worked.size && ![...worked].some((target) => text.includes(target))) uncovering.add(toolCallId);
		else worked.clear();
	});
	return uncovering;
}
