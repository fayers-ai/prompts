// Keeps the system prompt unchanged between turns so the prompt cache stays valid.
import { getCurrentSystemMessage } from "@earendil-works/pi-ai";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { branchOf } from "./pi-context/branch.ts";
import { switchState, takeSwitchedPrefix } from "./pi-context/cd/prefix.ts";

const CWD_SECTION = "cwd";
const MOVED_SECTIONS = [CWD_SECTION];
const BUILT_IN_SECTIONS = new Set(["preamble", "tools", "rules", "docs", "addendum", "project_context", "skills", CWD_SECTION]);
// MCP extensions list their servers here and rewrite the list when a server connects or drops
export const LISTING_SECTIONS = new Set(["mcp_servers", "codemode", "human-mcp"]);
export const FROZEN_SECTIONS = new Set([
	...[...BUILT_IN_SECTIONS].filter((name) => !["tools", "rules", ...MOVED_SECTIONS].includes(name)),
	...LISTING_SECTIONS,
]);

type Message = {
	role: string;
	content?: string | unknown[];
	timestamp?: number;
	sections?: Record<string, string | null>;
	toolsAdded?: unknown[];
	toolsRemoved?: unknown[];
};
type Options = { triggered: boolean; since: number };

function isEmptySystemMessage(message: Message): boolean {
	return !message.content?.length && !message.toolsAdded?.length && !message.toolsRemoved?.length;
}

export function stabilizeSystemMessages(messages: Message[], options: Options): Message[] | undefined {
	let changed = false;
	const known = new Map<string, string>();
	const stabilized = messages.flatMap((message, index) => {
		const seen = new Map(known);
		if (message.role === "system")
			for (const [name, text] of Object.entries(message.sections ?? {})) text === null ? known.delete(name) : known.set(name, text);
		if (index === 0 || message.role !== "system" || !message.sections) return [message];
		const reAdded = (name: string) =>
			messages.slice(index + 1).some((later) => later.role === "system" && typeof later.sections?.[name] === "string");
		const sections = Object.fromEntries(
			Object.entries(message.sections).filter(
				([name, text]) =>
					text !== null
						? !FROZEN_SECTIONS.has(name) && seen.get(name) !== text
						: !LISTING_SECTIONS.has(name) &&
						!reAdded(name) &&
						(!options.triggered || (message.timestamp ?? 0) <= options.since || BUILT_IN_SECTIONS.has(name)),
			),
		);
		if (Object.keys(sections).length === Object.keys(message.sections).length) return [message];
		changed = true;
		const kept = { ...message, sections };
		return Object.keys(sections).length === 0 && isEmptySystemMessage(message) ? [] : [kept];
	});
	return changed ? stabilized : undefined;
}

// A reinstall that only edits a tool's description removes and re-adds the tool, which rewrites the cached prefix, so the first definition stays.
export function freezeTools(messages: Message[]): Message[] | undefined {
	const present = new Set<string>();
	let changed = false;
	const nameOf = (tool: unknown) => (tool as { name: string }).name;
	const frozen = messages.flatMap((message, index) => {
		if (message.role !== "system" || (!message.toolsAdded?.length && !message.toolsRemoved?.length)) return [message];
		const kept = index === 0 ? undefined : new Set((message.toolsAdded ?? []).map(nameOf).filter((name) => present.has(name) && (message.toolsRemoved ?? []).some((tool) => nameOf(tool) === name)));
		const toolsAdded = (message.toolsAdded ?? []).filter((tool) => !kept?.has(nameOf(tool)));
		const toolsRemoved = (message.toolsRemoved ?? []).filter((tool) => !kept?.has(nameOf(tool)));
		for (const tool of toolsRemoved) present.delete(nameOf(tool));
		for (const tool of toolsAdded) present.add(nameOf(tool));
		if (!kept?.size) return [message];
		changed = true;
		const { toolsAdded: _added, toolsRemoved: _removed, ...rest } = message;
		const next = { ...rest, ...(toolsAdded.length ? { toolsAdded } : {}), ...(toolsRemoved.length ? { toolsRemoved } : {}) };
		return isEmptySystemMessage(next) && !Object.keys(next.sections ?? {}).length ? [] : [next];
	});
	return changed ? frozen : undefined;
}

export function stabilizeMergedHead(messages: Message[], branchSystemMessages: Message[], options: Options): Message[] | undefined {
	const [head, ...rest] = messages;
	if (head?.role !== "system" || rest.some((message) => message.role === "system")) return undefined;
	if (JSON.stringify(getCurrentSystemMessage(branchSystemMessages as never)?.sections) !== JSON.stringify(head.sections)) return undefined;
	const stabilized = stabilizeSystemMessages(branchSystemMessages, options);
	return stabilized && [{ ...head, sections: getCurrentSystemMessage(stabilized as never)?.sections }, ...rest];
}

const asBlocks = (texts: string[]) => texts.map((text) => ({ type: "text", text }));
const withBlocks = (message: Message, before: unknown[], after: unknown[]) => {
	const text = typeof message.content === "string" ? (message.content ? [{ type: "text", text: message.content }] : []) : (message.content ?? []);
	return { ...message, content: [...before, ...text, ...after] };
};

// The frozen listings hide a server that connects later, so its new lines go once into the first message after the change.
// A line that is a prefix of a known line, such as a server listed before it connects, is not new.
export function addLateServerLines(messages: Message[]): Message[] | undefined {
	const known: string[] = [];
	const addedBefore = new Map<number, string[]>();
	let pending: string[] = [];
	messages.forEach((message, index) => {
		if (message.role !== "system" && pending.length > 0) {
			addedBefore.set(index, pending);
			pending = [];
		}
		if (message.role !== "system" || !message.sections) return;
		for (const [name, text] of Object.entries(message.sections)) {
			if (!LISTING_SECTIONS.has(name) || typeof text !== "string") continue;
			const lines = text.split("\n").filter((line) => line.trim() && line !== `<${name}>` && line !== `</${name}>`);
			const fresh = lines.filter((line) => !known.some((seen) => seen.startsWith(line)));
			known.push(...fresh);
			if (index > 0 && fresh.length > 0) pending.push(`<${name}>\n${fresh.join("\n")}\n</${name}>`);
		}
	});
	if (addedBefore.size === 0) return undefined;
	return messages.map((message, index) => (addedBefore.has(index) ? withBlocks(message, [], asBlocks(addedBefore.get(index)!)) : message));
}

// A fold keeps system messages but drops the turns around them, which can leave one after an assistant message, and the API rejects that.
// It moves to after the next user message, or is held back until one exists.
export function moveSystemAfterUser(messages: Message[]): Message[] | undefined {
	const out: Message[] = [];
	let held: Message[] = [];
	let previous = "system";
	let changed = false;
	messages.forEach((message, index) => {
		if (message.role !== "system") {
			out.push(message);
			previous = message.role;
			if (held.length > 0 && ["user", "custom"].includes(message.role)) {
				out.push(...held);
				held = [];
				previous = "system";
			}
		} else if (index === 0 || ["system", "user", "custom", "toolResult"].includes(previous)) out.push(message);
		else {
			held.push(message);
			changed = true;
		}
	});
	return changed ? out : undefined;
}

// A startup turn can hold only custom messages, so the first custom message counts too and cwd never moves later.
export function moveCwdToFirstUserMessage(messages: Message[]): Message[] | undefined {
	const firstUser = messages.findIndex((message) => message.role === "user" || message.role === "custom");
	const current = new Map<string, string | undefined>();
	const initial: string[] = [];
	const changedBefore = new Map<number, string[]>();
	let pending: string[] = [];
	messages.forEach((message, index) => {
		if (message.role !== "system" && pending.length > 0) {
			changedBefore.set(index, pending);
			pending = [];
		}
		if (message.role !== "system" || !message.sections) return;
		for (const name of MOVED_SECTIONS) {
			if (!(name in message.sections)) continue;
			const text = message.sections[name];
			// shortcut: a removed cwd leaves the first cwd in place and adds no marker, upgrade if cwd is ever removed
			if (typeof text !== "string") current.set(name, undefined);
			else if (!current.has(name)) initial.push(text);
			else if (current.get(name) !== text) pending.push(text);
			if (typeof text === "string") current.set(name, text);
		}
	});
	if (firstUser < 0 || initial.length === 0) return undefined;
	return messages.flatMap((message, index) => {
		if (index === firstUser || changedBefore.has(index))
			return [withBlocks(message, index === firstUser ? asBlocks(initial) : [], asBlocks(changedBefore.get(index) ?? []))];
		if (message.role !== "system" || !message.sections || !MOVED_SECTIONS.some((name) => name in message.sections!)) return [message];
		const sections = Object.fromEntries(Object.entries(message.sections).filter(([name]) => !MOVED_SECTIONS.includes(name)));
		return index > 0 && Object.keys(sections).length === 0 && isEmptySystemMessage(message) ? [] : [{ ...message, sections }];
	});
}

export function foldsSystemMessages(model: { api?: string; compat?: object } | undefined): boolean {
	return (
		model !== undefined &&
		(model.api === "bedrock-converse-stream" ||
			(model.compat as { supportsMidConvoSystemMessages?: boolean } | undefined)?.supportsMidConvoSystemMessages !== true)
	);
}

type Prefix = { system?: unknown; tools?: unknown; toolConfig?: { tools?: unknown }; instructions?: unknown; input?: unknown };

// openai-responses carries the prefix in `instructions` and in the system or developer items that open `input`
function leadingInstructions(input: unknown): unknown {
	if (!Array.isArray(input)) return undefined;
	const head = input.findIndex((item) => !["system", "developer"].includes((item as { role?: string } | null)?.role ?? ""));
	return head === 0 ? undefined : input.slice(0, head < 0 ? input.length : head);
}

export function changedPrefixParts(previous: Record<string, string>, payload: Prefix): { current: Record<string, string>; changed: string[] } {
	const parts = { system: payload.system, tools: payload.toolConfig?.tools ?? payload.tools, instructions: payload.instructions, input: leadingInstructions(payload.input) };
	const current = Object.fromEntries(Object.entries(parts).flatMap(([name, value]) => (value === undefined ? [] : [[name, JSON.stringify(value)]])));
	const names = Object.keys(previous).length === 0 ? [] : [...new Set([...Object.keys(previous), ...Object.keys(current)])];
	return { current, changed: names.filter((name) => previous[name] !== current[name]) };
}

// A system patch entry explains a changed prefix, except right after a directory switch.
function reportDrift(notify: (message: string, level: "warning") => void, changed: string[], afterSwitch: boolean, knownPatch: boolean): void {
	if (changed.length === 0) return;
	if (afterSwitch) notify(`prefix changed by the directory switch: ${changed.join("|")}`, "warning");
	else if (!knownPatch) notify(`prefix changed: ${changed.join("|")}`, "warning");
}

// A /cd switch loads a new copy of this extension, so it reads the old prefix back from a global store (afterSwitch).
const lastUserAt = (sessionManager: Parameters<typeof branchOf>[0]): number =>
	branchOf(sessionManager)
		.flatMap((entry) => (entry.type === "message" && entry.message.role === "user" ? [entry.message.timestamp] : []))
		.pop() ?? 0;

export default function (pi: ExtensionAPI) {
	let previousPrefix: Record<string, string> = {};
	let systemEntries = 0;
	let pendingPrompted = false;
	let triggered = false;
	let lastPromptedAt = 0;
	let afterSwitch = false;
	pi.on("session_start", (_event, ctx) => {
		pendingPrompted = false;
		triggered = false;
		const carried = takeSwitchedPrefix();
		afterSwitch = carried !== undefined;
		previousPrefix = carried ?? {};
		systemEntries = 0;
		lastPromptedAt = lastUserAt(ctx.sessionManager);
	});
	pi.on("before_agent_start", () => {
		pendingPrompted = true;
	});
	pi.on("agent_start", () => {
		if (pendingPrompted) lastPromptedAt = Date.now();
		triggered = !pendingPrompted;
		pendingPrompted = false;
	});
	pi.on("before_provider_request", (event, ctx) => {
		const { current, changed } = changedPrefixParts(previousPrefix, event.payload as Prefix);
		if (Object.keys(current).length === 0) return;
		const entries = branchOf(ctx.sessionManager).filter((entry) => entry.type === "message" && entry.message.role === "system").length;
		reportDrift((message, level) => ctx.ui.notify(message, level), changed, afterSwitch, entries !== systemEntries);
		afterSwitch = false;
		previousPrefix = current;
		switchState().prefix = current;
		systemEntries = entries;
	});
	pi.on("context_with_system", (event, ctx) => {
		const eventMessages = event.messages as Message[];
		let stabilized: Message[] | undefined;
		if (foldsSystemMessages(ctx.model)) {
			const options = { triggered, since: lastPromptedAt };
			const branch = branchOf(ctx.sessionManager);
			const branchSystemMessages = branch
				.slice(Math.max(branch.map((entry) => entry.type).lastIndexOf("compaction"), 0))
				.flatMap((entry) =>
					entry.type === "message" && entry.message.role === "system"
						? [entry.message as Message]
						: entry.type === "compaction" && entry.systemMessage
							? [entry.systemMessage as Message]
							: [],
				);
			stabilized =
				stabilizeSystemMessages(addLateServerLines(eventMessages) ?? eventMessages, options) ?? stabilizeMergedHead(eventMessages, branchSystemMessages, options);
		}
		stabilized = freezeTools(stabilized ?? eventMessages) ?? stabilized;
		const moved = moveCwdToFirstUserMessage(stabilized ?? eventMessages) ?? stabilized;
		const messages = moveSystemAfterUser(moved ?? eventMessages) ?? moved;
		return messages && { messages: messages as typeof event.messages };
	});
}
