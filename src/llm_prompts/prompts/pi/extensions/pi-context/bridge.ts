// Lets a delegate call main's MCP tools over a unix socket, so a fork starts no MCP servers of its own.
import { randomUUID } from "node:crypto";
import fs from "node:fs";
import os from "node:os";
import net from "node:net";
import path from "node:path";
import type { ExtensionAPI, ExtensionToolContext } from "@earendil-works/pi-coding-agent";
import { declaredRole, decide, isProxied, mayUse, type ReadMcp, type Role, withReadMcp } from "./roles.ts";

export type BridgeResult = { content: { type: string; text?: string }[]; details?: unknown; structuredContent?: unknown; isError: boolean };
type Request = { id: number; tool: string; args: unknown };
type Reply = { id: number; result?: BridgeResult; error?: string };

export type BridgeOptions = {
	role: Role;
	/** Runs the call in main, through its hooks. */
	execute: (tool: string, args: unknown, signal?: AbortSignal) => Promise<BridgeResult>;
};

/** The smallest unix socket path limit across platforms (macOS 104 bytes, Linux 108). */
const MAX_SOCKET_PATH_BYTES = 104;
const SOCKET_NAME = "b.sock";

/** Creates a private directory whose socket path stays under 104 bytes on every OS. */
export function makeSocketDir(): string {
	const tmp = os.tmpdir();
	const base = Buffer.byteLength(path.join(tmp, "pi-XXXXXX", SOCKET_NAME)) < MAX_SOCKET_PATH_BYTES ? tmp : "/tmp";
	return fs.mkdtempSync(path.join(base, "pi-"));
}


/** Calls `onRecord` for every complete LF-terminated JSON record on the socket. */
function readRecords(socket: net.Socket, onRecord: (record: Record<string, unknown>) => void): void {
	let buffer = "";
	socket.setEncoding("utf8");
	socket.on("data", (chunk: string) => {
		buffer += chunk;
		for (let end = buffer.indexOf("\n"); end >= 0; end = buffer.indexOf("\n")) {
			const line = buffer.slice(0, end);
			buffer = buffer.slice(end + 1);
			try {
				onRecord(JSON.parse(line));
			} catch {
				socket.destroy();
			}
		}
	});
	socket.on("error", () => undefined);
}

const send = (socket: net.Socket, record: Reply | Request) => void (!socket.destroyed && socket.write(`${JSON.stringify(record)}\n`));

/** Serves the role's MCP calls on a socket in a fresh private directory, removed on close. */
export async function serveBridge({ role, execute }: BridgeOptions): Promise<{ socket: string; close(): Promise<void> }> {
	const socketDir = makeSocketDir();
	const socketPath = path.join(socketDir, SOCKET_NAME);
	const connections = new Set<net.Socket>();
	const server = net.createServer((connection) => {
		connections.add(connection);
		connection.once("close", () => connections.delete(connection));
		readRecords(connection, (record) => {
			const { id, tool, args } = record as Request;
			if (!isProxied(tool)) return send(connection, { id, error: `${tool} is not an MCP tool` });
			const blocked = decide(role, tool, (args ?? {}) as Record<string, unknown>);
			if (blocked) return send(connection, { id, error: blocked.reason });
			execute(tool, args).then(
				(result) => send(connection, { id, result }),
				(error: Error) => send(connection, { id, error: error.message }),
			);
		});
	});
	await new Promise<void>((resolve, reject) => {
		server.once("error", reject);
		server.listen(socketPath, () => resolve());
	});
	server.on("error", () => undefined);
	fs.chmodSync(socketPath, 0o600);
	return {
		socket: socketPath,
		close: () =>
			new Promise<void>((resolve) => {
				for (const connection of connections) connection.destroy();
				server.close(() => (fs.rmSync(socketDir, { recursive: true, force: true }), resolve()));
			}),
	};
}

export type BridgeClient = {
	call(tool: string, args: unknown): Promise<BridgeResult>;
	close(): void;
};

/** Connects to a bridge. A call rejects with the refusal or failure text. */
export async function connectBridge(socketPath: string): Promise<BridgeClient> {
	const socket = net.connect(socketPath);
	await new Promise<void>((resolve, reject) => {
		socket.once("error", reject);
		socket.once("connect", () => resolve());
	});
	const pending = new Map<number, { resolve: (result: BridgeResult) => void; reject: (error: Error) => void }>();
	let nextId = 0;
	readRecords(socket, (record) => {
		const { id, result, error } = record as Reply;
		const waiting = pending.get(id);
		pending.delete(id);
		if (!waiting) return;
		if (result) waiting.resolve(result);
		else waiting.reject(new Error(error ?? "empty bridge reply"));
	});
	socket.once("close", () => {
		for (const waiting of pending.values()) waiting.reject(new Error("the MCP bridge to the parent session closed"));
		pending.clear();
	});
	return {
		call: (tool, args) =>
			new Promise<BridgeResult>((resolve, reject) => {
				const id = nextId++;
				pending.set(id, { resolve, reject });
				send(socket, { id, tool, args });
			}),
		close: () => void socket.destroy(),
	};
}

export type ProxyTool = { name: string; description: string; parameters: unknown; exposure: string; namespace?: unknown; annotations?: unknown; outputSchema?: unknown };
/** What a delegate needs to declare the same tools and MCP servers section as main. */
export type MainDescription = { activeTools: string[]; tools: ProxyTool[]; section?: string };
export type BridgeConfig = MainDescription & { socket: string };

const SERVERS_SECTION = "mcp_servers";
const SECTION_PATTERN = new RegExp(`<${SERVERS_SECTION}>\\n([\\s\\S]*?)\\n</${SERVERS_SECTION}>`);

/** Describes main's tools and servers section, cut to the tools `role` may use when given. Output schemas come from `ctx.tools`, else from `earlier`, as a context outside a tool call has no `tools`. */
export function describeMain(pi: ExtensionAPI, ctx: Pick<ExtensionToolContext, "getSystemPrompt"> & Partial<Pick<ExtensionToolContext, "tools">>, role?: Role, earlier: { name: string; outputSchema?: unknown }[] = []): MainDescription {
	const schemas: readonly { name: string; outputSchema?: unknown }[] = ctx.tools ?? earlier;
	const allowed = (name: string) => !role || mayUse(role, name);
	const tools = pi.getAllTools().filter(({ name }) => isProxied(name) && allowed(name));
	return {
		activeTools: [...new Set([...pi.getActiveTools(), ...(role?.tools ?? []).filter((name) => pi.getAllTools().some((tool) => tool.name === name))])].filter(allowed),
		tools: tools.map(({ name, description, parameters, exposure, namespace, annotations }) => ({ name, description, parameters, exposure, namespace, annotations, outputSchema: schemas.find((tool) => tool.name === name)?.outputSchema })),
		section: SECTION_PATTERN.exec(ctx.getSystemPrompt())?.[1],
	};
}

/** The bridge config cut to the tools `role` may use. */
export const narrowBridge = (config: BridgeConfig, role: Role): BridgeConfig => ({ ...config, activeTools: config.activeTools.filter((name) => mayUse(role, name)), tools: config.tools.filter(({ name }) => mayUse(role, name)) });

/** The bridge a team forwards to a delegate of `role`, cut to the tools `role` may use, or for a `cold` worker to the tools its role declares, so a reader stub and the writers copied from it declare the same tools. */
export const forwardedBridge = (forward: BridgeConfig, role: Role, readMcp: ReadMcp[], cold: boolean): BridgeConfig => narrowBridge(forward, withReadMcp(cold ? declaredRole(role) : role, readMcp));

/** The bridge the handshake file describes, or undefined for a delegate that runs its own MCP servers. */
export function readBridgeConfig(handshakeFile: string): BridgeConfig | undefined {
	try {
		return (JSON.parse(fs.readFileSync(handshakeFile, "utf8")) as { bridge?: BridgeConfig }).bridge;
	} catch {
		return undefined;
	}
}

type Prefix = { system?: unknown; tools?: unknown; toolConfig?: { tools?: unknown[] }; prompt_cache_key?: unknown; messages?: unknown[] };
const prefixOf = ({ system, tools, toolConfig, prompt_cache_key, messages }: Prefix): Prefix => ({
	system,
	...(tools !== undefined && { tools }),
	...(toolConfig !== undefined && { toolConfig }),
	...(prompt_cache_key !== undefined && { prompt_cache_key }),
	...(messages !== undefined && { messages }),
});
type Marked = Record<string, unknown> & { content?: unknown };
const isObject = (value: unknown): value is Marked => Boolean(value && typeof value === "object" && !Array.isArray(value));
const withoutCacheControl = (value: unknown) => {
	if (!isObject(value)) return value;
	const copy = { ...value };
	delete copy.cache_control;
	return copy;
};
/** `message` without the provider's cache markers: its own and its content blocks' `cache_control`, and its `cachePoint` content blocks. Key order stays. */
const withoutMarkers = (message: unknown) => {
	const copy = withoutCacheControl(message);
	if (isObject(copy) && Array.isArray(copy.content)) copy.content = copy.content.filter((block) => !(isObject(block) && "cachePoint" in block)).map(withoutCacheControl);
	return copy;
};
/** `message` as JSON without cache markers, with string content as one text block, as pi sends the newest message to mark it. */
const unmarked = (message: unknown) => {
	const copy = withoutMarkers(message);
	if (isObject(copy) && typeof copy.content === "string") copy.content = [{ type: "text", text: copy.content }];
	return JSON.stringify(copy);
};
/** `own` with the messages up to and including main's last one replaced by `lead`, the messages main sent, without their cache markers so `own`'s stay within the provider's limit. A thinking block then keeps the bytes main sent it with. Undefined unless `own` starts with main's first message, as it stops doing after its compaction, and holds main's last message exactly once. */
function withLeadMessages(lead: unknown[] | undefined, own: unknown[] | undefined): unknown[] | undefined {
	if (!lead?.length || !own?.length || unmarked(own[0]) !== unmarked(lead[0])) return undefined;
	const last = unmarked(lead.at(-1));
	const at = own.map(unmarked).flatMap((message, index) => (message === last ? [index] : []));
	return at.length === 1 ? [...lead.map(withoutMarkers), ...own.slice(at[0] + 1)] : undefined;
}
type Tool = { name?: string; input_schema?: unknown; toolSpec?: { name?: string; inputSchema?: unknown } };
const toolsOf = ({ tools, toolConfig }: Prefix): Tool[] => (tools ?? toolConfig?.tools ?? []) as Tool[];
const signaturesOf = (prefix: Prefix): string[] => toolsOf(prefix).map((tool) => JSON.stringify([tool.name ?? tool.toolSpec?.name, tool.input_schema ?? tool.toolSpec?.inputSchema]));
const toolSignatures = (prefix: Prefix): string => JSON.stringify(signaturesOf(prefix).sort());
type Schema = { properties?: Record<string, unknown>; required?: string[] };
/** The JSON Schema keywords whose values are data, not schemas, so a `description` key inside them is part of a value. */
const VALUE_KEYWORDS = new Set(["const", "enum", "default", "examples"]);
/** `schema` with the `description` of each schema node left out, as rewording one changes no call it accepts. */
const undescribed = (schema: unknown): unknown =>
	Array.isArray(schema) ? schema.map(undescribed) : schema && typeof schema === "object" ? Object.fromEntries(Object.entries(schema).flatMap(([key, value]) => (key === "description" && typeof value === "string" ? [] : [[key, VALUE_KEYWORDS.has(key) ? value : undescribed(value)]]))) : schema;
const accepted = (schema: unknown): string => JSON.stringify(undescribed(schema));
/** True when `own` takes each parameter `main` takes, unchanged but for its descriptions, and requires none `main` does not, so a call made under `main` still fits `own`. */
const extendsSchema = ({ properties: mainProperties = {}, required: mainRequired = [], ...main }: Schema = {}, { properties: ownProperties = {}, required: ownRequired = [], ...own }: Schema = {}): boolean =>
	JSON.stringify(main) === JSON.stringify(own) &&
	Object.entries(mainProperties).every(([key, schema]) => accepted(ownProperties[key]) === accepted(schema)) &&
	ownRequired.every((key) => mainRequired.includes(key));

let lastPrefix: Prefix | undefined;
/** Remembers the system prompt, tools and messages, as sent, of the latest provider request of main or a team that declares tools, which a compaction summary does not. */
export function trackPrefix(pi: ExtensionAPI): void {
	pi.on("before_provider_request", ({ payload }) => {
		if (toolsOf(payload as Prefix).length) lastPrefix = prefixOf(payload as Prefix);
	});
}

export const LEAD_PREFIX_FILE = "lead-prefix.json";
/** The custom entry a warm fork appends, once per reason, when it sends its own prefix instead of main's. */
export const LEAD_PREFIX_MISS = "lead-prefix-miss";

/** Writes the system prompt, tools and messages of the forking session's latest provider request into a warm fork's run directory. */
export function writeLeadPrefix(dir: string): void {
	if (lastPrefix) fs.writeFileSync(path.join(dir, LEAD_PREFIX_FILE), JSON.stringify(lastPrefix), { mode: 0o600 });
}

/** Sends `cacheKey` as the prompt cache key of each request that has one, so a cold worker continuing a copied session reuses its source's cache. */
export function useCacheKey(pi: ExtensionAPI, cacheKey: string): void {
	pi.on("before_provider_request", ({ payload }) => ((payload as Prefix).prompt_cache_key === undefined ? undefined : { ...(payload as object), prompt_cache_key: cacheKey }));
}
/** In a warm fork: sends the forking session's system prompt (cwd included), tools, prompt cache key and messages verbatim in place of its own, followed by the messages the fork added, when that session declares each of its tools with parameters the fork's tools still accept, so its requests read that session's prompt cache. The fork's own task carries any worktree line. A call to a tool of that session's that the fork lacks or its role blocks fails at execution. */
export function useLeadPrefix(pi: ExtensionAPI, handshakeFile: string): void {
	const missed = new Set<string>();
	const miss = (reason: string) => {
		if (!missed.has(reason)) pi.appendEntry(LEAD_PREFIX_MISS, { reason });
		missed.add(reason);
	};
	let lead: Prefix;
	try {
		lead = JSON.parse(fs.readFileSync(path.join(path.dirname(handshakeFile), LEAD_PREFIX_FILE), "utf8")) as Prefix;
	} catch {
		return void pi.on("before_provider_request", ({ payload }) => void (toolsOf(payload as Prefix).length && miss(`no ${LEAD_PREFIX_FILE}`)));
	}
	const schemaOf = (tool: Tool) => (tool.input_schema ?? (tool.toolSpec?.inputSchema as { json?: unknown } | undefined)?.json) as Schema | undefined;
	const leads = new Map(toolsOf(lead).map((tool) => [tool.name ?? tool.toolSpec?.name, schemaOf(tool)]));
	pi.on("before_provider_request", ({ payload }) => {
		const own = payload as Prefix;
		const covered = (tool: Tool) => {
			const name = tool.name ?? tool.toolSpec?.name;
			return leads.has(name) && extendsSchema(leads.get(name), schemaOf(tool));
		};
		if (!toolsOf(own).length) return undefined;
		const uncovered = toolsOf(own).find((tool) => !covered(tool));
		if (uncovered) return void miss(`main's prefix does not cover tool ${uncovered.name ?? uncovered.toolSpec?.name}`);
		const { system: _system, tools: _tools, toolConfig: _toolConfig, ...rest } = own as Record<string, unknown>;
		const { prompt_cache_key, messages: leadMessages, ...prefix } = lead;
		const messages = withLeadMessages(leadMessages, own.messages);
		if (leadMessages?.length && !messages) miss("main's last message is not in its messages exactly once");
		return { ...rest, ...prefix, ...(messages && { messages }), ...(own.prompt_cache_key !== undefined && prompt_cache_key !== undefined && { prompt_cache_key }) };
	});
}

export const STUB_PREFIX_FILE = "stub-prefix.json";

/** In a cold worker: records the system prompt and tools of its first request that declares tools, and once a copy of its session holds that record, sends that system prompt in place of its own, with those tools too when it declares the same ones. A thinking block is signed against the system prompt it was made with, so a copy that sent another one would be rejected. */
export function useStubPrefix(pi: ExtensionAPI, handshakeFile: string): void {
	const file = path.join(path.dirname(handshakeFile), STUB_PREFIX_FILE);
	pi.on("before_provider_request", ({ payload }) => {
		const own = payload as Prefix;
		if (!toolsOf(own).length) return undefined;
		if (!fs.existsSync(file)) {
			const temp = `${file}.${randomUUID()}.tmp`;
			fs.writeFileSync(temp, JSON.stringify(prefixOf({ system: own.system, tools: own.tools, toolConfig: own.toolConfig })), { mode: 0o600 });
			return void fs.renameSync(temp, file);
		}
		let stub: Prefix;
		try {
			stub = JSON.parse(fs.readFileSync(file, "utf8")) as Prefix;
		} catch {
			return undefined;
		}
		if (toolSignatures(own) !== toolSignatures(stub)) return { ...(own as object), system: stub.system };
		const { system: _system, tools: _tools, toolConfig: _toolConfig, ...rest } = own as Record<string, unknown>;
		return { ...rest, ...stub };
	});
}

type SystemMessage = { role: string; content?: string | unknown[]; toolsAdded?: unknown[]; toolsRemoved?: unknown[]; sections?: Record<string, string | null> };
/** The `- <namespace> (<reach>)` head of each server line, and the omitted-servers line. */
const serverHeads = (section: string | null | undefined) => [...(section ?? "").matchAll(/^- (?:\S+ \(\w+\)|.* more servers?;.*)/gm)].map(([head]) => head).join("\n");

/** In a delegate: sends `section` as the MCP servers section of each request in place of its own and of each later change to it while they list the same servers, so its prompt stays the one its first run sent. */
export function useServersSection(pi: ExtensionAPI, section: string): void {
	pi.on("context_with_system", ({ messages }) => {
		let pinned = false;
		return {
			messages: (messages as SystemMessage[]).flatMap((message, index) => {
				if (message.role !== "system" || !message.sections || (index > 0 && !(SERVERS_SECTION in message.sections))) return [message];
				const { [SERVERS_SECTION]: own, ...sections } = message.sections;
				const sameServers = serverHeads(own) === serverHeads(section);
				if (index === 0) pinned = sameServers;
				if (!pinned || !sameServers) {
					pinned = false;
					return [message];
				}
				if (index === 0) return [{ ...message, sections: { ...sections, [SERVERS_SECTION]: section } }];
				return Object.keys(sections).length || message.content?.length || message.toolsAdded?.length || message.toolsRemoved?.length ? [{ ...message, sections }] : [];
			}) as never,
		};
	});
}

/** True when each line of `section` names a `codemode` server one of `tools` belongs to, so the codemode section lists them all. */
const listedByCodemode = (section: string, tools: ProxyTool[]) => {
	const namespaces = new Set(tools.map(({ namespace }) => (namespace as { name?: string } | undefined)?.name));
	const lines = section.split("\n").filter((line) => line.startsWith("- "));
	return lines.length > 0 && lines.every((line) => namespaces.has(/^- (\S+) \(codemode\)/.exec(line)?.[1]));
};

/** In a delegate without MCP servers: registers main's MCP tools as proxies and declares main's tools, and main's servers section unless the codemode section lists its servers. */
export function registerChildBridge(pi: ExtensionAPI, config: BridgeConfig): void {
	let connection: Promise<BridgeClient> | undefined;
	const connected = () =>
		(connection ??= connectBridge(config.socket).catch((error: Error) => {
			connection = undefined;
			throw error;
		}));
	for (const { name, description, parameters, exposure, namespace, annotations, outputSchema } of config.tools) {
		pi.registerTool({
			name,
			label: name,
			description,
			parameters: parameters as never,
			exposure: exposure as never,
			namespace: namespace as never,
			annotations: annotations as never,
			outputSchema: outputSchema as never,
			async execute(_id, params) {
				const { content, details, structuredContent, isError } = await (await connected()).call(name, params);
				if (isError) throw new Error(content.map((block) => block.text ?? "").join("\n"));
				return { content, details, structuredContent } as never;
			},
		});
	}
	pi.on("session_start", () => {
		// pi keeps active tools in place and appends the rest, so clearing first gives main's order.
		pi.setActiveTools([]);
		pi.setActiveTools(config.activeTools);
	});
	pi.on("before_agent_start", ({ systemPromptOptions: { sections } }) => {
		if (config.section && !listedByCodemode(config.section, config.tools)) sections[SERVERS_SECTION] = config.section;
		else delete sections[SERVERS_SECTION];
	});
}
