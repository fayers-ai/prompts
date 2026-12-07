// Allows a permission ask for an MCP tool that is read-only, by its readOnlyHint or, without one, by its name.
// Config: settings.json llmPrompts.permissions.readMcpDeny (array of globs over full tool names, mcp__<server>__<tool>, that the read-mcp link never allows, for read tools that expose private data)
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

type Verdict = { kind: "allow" | "defer" };
type AskDetails = { payload?: { kind?: string; request?: { toolName?: string | null } } };
type PermissionsService = { registerAuthorizer: (name: string, authorize: (details: unknown) => Promise<Verdict>) => () => void };
type Annotations = { readOnlyHint?: boolean };

const LINK = "read-mcp";
const SERVICES_KEY = Symbol.for("@gotgenes/pi-permission-system:session-services");
const STATE_WORDS = ["mark", "set", "write", "create", "delete", "update", "add", "remove", "send", "post", "put", "move", "archive", "clear", "reset", "toggle", "save", "upsert", "patch", "modify", "submit", "start", "stop", "approve", "merge", "execute", "invoke", "apply", "accept", "reply", "edit", "rotate", "cancel", "revise", "request", "upload", "confirm", "rate", "install", "deploy", "trigger"];
const READ_WORDS = ["get", "list", "search", "describe", "read"];
const wordsOf = (tool: string) => tool.split(/[_.-]|(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])/).map((word) => word.toLowerCase());

/** Whether the tool's name reads as read-only: it has a word of `READ_WORDS`, does not start with "run", and has no word of `STATE_WORDS`, a best-effort deny list of state-changing verbs. */
const readNamed = (tool: string) => {
	const words = wordsOf(tool);
	return words[0] !== "run" && words.some((word) => READ_WORDS.includes(word)) && !words.some((word) => STATE_WORDS.includes(word));
};

export const globRegExp = (pattern: string) => new RegExp(`^${pattern.replace(/[.+?^${}()|[\]\\]/g, "\\$&").replace(/\*/g, ".*")}$`);

/** Whether the MCP tool `name` (`mcp__<server>__<tool>`) is read-only: no "write" in its tool part, and a true `readOnlyHint` or, without one, a read-only name. */
export const isReadOnlyTool = (name: string, annotations?: Annotations): boolean => {
	const tool = name.split("__").slice(2).join("__");
	return name.startsWith("mcp__") && !/write/i.test(tool) && (annotations?.readOnlyHint ?? readNamed(tool));
};

export default function (pi: ExtensionAPI) {
	const disposers: (() => void)[] = [];
	const denied = (name: string) => {
		const globs = (pi.getSettings?.() as { llmPrompts?: { permissions?: { readMcpDeny?: unknown } } } | undefined)?.llmPrompts?.permissions?.readMcpDeny;
		return Array.isArray(globs) && globs.some((glob) => typeof glob === "string" && globRegExp(glob).test(name));
	};
	const authorize = async (details: unknown): Promise<Verdict> => {
		const { kind, request } = (details as AskDetails).payload ?? {};
		const name = request?.toolName ?? "";
		const annotations = (pi.getAllTools() as { name: string; annotations?: Annotations }[]).find((tool) => tool.name === name)?.annotations;
		return { kind: kind === "mcp" && isReadOnlyTool(name, annotations) && !denied(name) ? "allow" : "defer" };
	};

	pi.events.on("permissions:ready", (data) => {
		const { sessionId } = data as { sessionId: string | null };
		const services = (globalThis as Record<symbol, unknown>)[SERVICES_KEY] as Map<string, PermissionsService> | undefined;
		const service = sessionId ? services?.get(sessionId) : undefined;
		if (!service) return;
		try {
			disposers.push(service.registerAuthorizer(LINK, authorize));
		} catch {
			// another extension already owns this authorizer name
		}
	});

	pi.on("session_shutdown", () => {
		for (const dispose of disposers.splice(0)) dispose();
	});
}
