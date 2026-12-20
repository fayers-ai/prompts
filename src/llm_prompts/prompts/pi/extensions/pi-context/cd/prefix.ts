// Keeps the request prefix of a session that /cd moved to another directory, so the prompt cache stays valid.
// The system prompt and tool list of the last turn in the old directory are saved as a session entry.
// After the switch the saved tools return in their order, the tools only the new directory enables follow them, the system prompt is left to the prompt-cache stabilizer, and the new directory, its context files and its rules go once in an appended message.
import path from "node:path";
import type { BeforeAgentStartEvent, ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent";
import { branchOf } from "../branch.ts";

export const PREFIX_ENTRY = "cd-prefix";
export const SWITCH_MESSAGE = "cd-context";

type Saved = { cwd: string; systemPrompt: string; tools: string[] };
type Entry = { type: string; customType?: string; data?: Saved; details?: { cwd?: string } };

// Set by /cd just before it switches, read by the prompt-cache stabilizer in the new session.
const SWITCH_FLAG = Symbol.for("llm-prompts.cd-switch");
type SwitchState = { prefix?: Record<string, string>; switching?: boolean };
export function switchState(): SwitchState {
	const store = globalThis as unknown as Record<symbol, SwitchState | undefined>;
	const state = store[SWITCH_FLAG] ?? {};
	store[SWITCH_FLAG] = state;
	return state;
}

// The prefix of the last request before a /cd switch, once, in the session the switch opened.
export function takeSwitchedPrefix(): Record<string, string> | undefined {
	const state = switchState();
	const prefix = state.switching ? state.prefix : undefined;
	state.switching = false;
	return prefix;
}

export function switchMessage(cwd: string, files: { path: string; content: string }[]): string {
	const sections = files.map((file) => `## ${file.path}\n\n${file.content}`);
	return [`The working directory is now ${cwd}. The system prompt still shows the earlier directory.`, ...sections].join("\n\n");
}

export function cdPrefix(pi: ExtensionAPI, event: BeforeAgentStartEvent, ctx: ExtensionContext) {
	const prompt = event.systemPrompt;
	if (!prompt) return undefined;
	const branch = branchOf(ctx.sessionManager) as readonly Entry[];
	const saved = branch.flatMap((entry) => (entry.type === "custom" && entry.customType === PREFIX_ENTRY && entry.data ? [entry.data] : [])).pop();
	const told = branch.flatMap((entry) => (entry.type === "custom_message" && entry.customType === SWITCH_MESSAGE && entry.details?.cwd ? [entry.details.cwd] : [])).pop();
	const tools = pi.getActiveTools();
	if (!saved || (saved.cwd === ctx.cwd && (told ?? saved.cwd) === ctx.cwd)) {
		const same = saved && saved.systemPrompt === prompt && saved.tools.join("\0") === tools.join("\0");
		if (!same) pi.appendEntry(PREFIX_ENTRY, { cwd: ctx.cwd, systemPrompt: prompt, tools } satisfies Saved);
		return undefined;
	}
	if (told === ctx.cwd) return undefined;
	const enabled = new Set(tools);
	const kept = new Set(saved.tools);
	pi.setActiveTools([...saved.tools.filter((name) => enabled.has(name)), ...tools.filter((name) => !kept.has(name))]);
	const files = event.systemPromptOptions.contextFiles.filter((file) => !saved.systemPrompt.includes(file.content));
	return { message: { customType: SWITCH_MESSAGE, content: switchMessage(path.resolve(ctx.cwd), files), display: false, details: { cwd: ctx.cwd } } };
}
