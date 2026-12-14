// Helps codemode scripts call MCP tools: parses JSON results, lists tool names and schemas, learns result shapes or reads a declared output schema, and points a direct call to a codemode-only tool at codemode.
// Config: mcpFullSchemaServers in pi-context/forks.json (from `full_schema_servers` under `[mcp]` in config.toml): the MCP servers whose tools the names list shows with every arg and its full nested type, uncapped
// Cache: mcp-hints-cache.json in the pi agent directory, holding the schemas and result shapes seen in earlier sessions
import fs from "node:fs";
import path from "node:path";
import { getAgentDir } from "@earendil-works/pi-coding-agent";
import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent";
import { isRecord } from "./core/value/index.js";
import { branchOf } from "./pi-context/branch.ts";
import { installedValue } from "./pi-context/installed.ts";
import { isForwarded } from "./pi-context/roles.ts";

const MCP_NAME = /^mcp__(.+?)__(.+)$/;
const SHAPE_KEY = /^[A-Za-z_$][\w$]{0,39}$/;
const DISTINCTIVE_NAME = /_|[a-z][A-Z]/;
const MESSAGE_TYPE = "mcp-hints";
const CODE_FENCE = /```[\s\S]*?(```|$)/g;
const LIMITS = { bareName: 8, notes: 3, noteChars: 8000, enumValues: 4, shapeKeys: 8, shapeDepth: 3, shapeChars: 300, labelChars: 120 };
/** The caps a full-schema server's names list entry uses in place of the LIMITS ones. Depth stops only a malformed, self-nesting schema. */
const UNCAPPED = { shapeKeys: Infinity, enumValues: Infinity, shapeDepth: 32 };
type Caps = { shapeKeys: number; enumValues: number };

type Json = Record<string, unknown>;
type Schema = { name: string; description: string; parameters?: unknown; outputSchema?: unknown; resultShape?: string; exposure?: string };
type Cache = Record<string, Schema>;

const serverOf = (name: string) => MCP_NAME.exec(name)?.[1];
const bareName = (name: string) => MCP_NAME.exec(name)?.[2] ?? name;
const cacheFile = () => path.join(getAgentDir(), "mcp-hints-cache.json");

/** The MCP servers whose tools the cache holds, by their names in tool names. */
export const cachedServers = () => new Set(Object.keys(readCache()).flatMap((name) => serverOf(name) ?? []));

function parseJson(text: string, depth = 2): object | undefined {
	let parsed: unknown;
	try {
		parsed = /^[{["]/.test(text.trim()) ? JSON.parse(text) : undefined;
	} catch {
		return undefined;
	}
	if (typeof parsed === "string") return depth > 1 ? parseJson(parsed, depth - 1) : undefined;
	return typeof parsed === "object" && parsed !== null ? parsed : undefined;
}

function parseFields(fields: Json): Json | undefined {
	const parsed = Object.entries(fields).map(([key, value]) => [key, typeof value === "string" ? parseJson(value) : undefined] as const);
	return parsed.some(([, value]) => value) ? Object.fromEntries(parsed.map(([key, value]) => [key, value ?? fields[key]])) : undefined;
}

function scriptValue(result: Json): Json | undefined {
	const { content, structuredContent: structured } = result as { content: Json[]; structuredContent?: unknown };
	const fromText = structured === undefined && content.length === 1 && content[0].type === "text" ? parseJson(String(content[0].text)) : undefined;
	const source = structured ?? fromText;
	const structuredContent = (isRecord(source) ? parseFields(source) : undefined) ?? fromText;
	return structuredContent && { ...result, structuredContent };
}

function shapeOf(value: unknown, depth: number): string {
	if (value === null || typeof value !== "object") return value === null ? "null" : typeof value;
	if (Array.isArray(value)) return value.length === 0 ? "[]" : `${shapeOf(value[0], depth)}[]`;
	if (depth === 0) return "{...}";
	const entries = Object.entries(value);
	if (entries.some(([key]) => !SHAPE_KEY.test(key))) return `{[key: string]: ${shapeOf(entries[0][1], depth - 1)}}`;
	const listed = entries.slice(0, LIMITS.shapeKeys).map(([key, item]) => `${key}: ${shapeOf(item, depth - 1)}`);
	return `{${[...listed, ...(entries.length > LIMITS.shapeKeys ? ["..."] : [])].join(", ")}}`;
}

function resultShape(value: unknown): string | undefined {
	const keys = isRecord(value) ? Object.keys(value) : [];
	const failure = keys.length > 0 && keys.every((key) => key === "error" || key === "status") && (keys.includes("error") || (value as Json).status === "error");
	if (value === undefined || failure) return undefined;
	return Array.from({ length: LIMITS.shapeDepth }, (_, i) => shapeOf(value, LIMITS.shapeDepth - i)).find((shape) => shape.length <= LIMITS.shapeChars);
}

/** A field list such as `name*, count: number`, marking required fields with `*` and leaving out the type of a string field. */
function fieldsOf(properties: Json, required: unknown, depth: number, caps: Caps = LIMITS): string {
	const needed = new Set(Array.isArray(required) ? required : []);
	const entries = Object.entries(properties);
	const listed = entries.slice(0, caps.shapeKeys).map(([key, property]) => {
		const type = typeOf(property, depth, caps);
		const name = needed.has(key) ? `${key}*` : key;
		return type === undefined || type === "string" ? name : `${name}: ${type}`;
	});
	return [...listed, ...(entries.length > caps.shapeKeys ? ["..."] : [])].join(", ");
}

/** The type of an arg, expanding nested object fields to `depth` levels and to fewer where that runs past the shape length cap. */
function argType(schema: unknown, full = false): string | undefined {
	if (full) return typeOf(schema, UNCAPPED.shapeDepth, UNCAPPED);
	const shapes = Array.from({ length: LIMITS.shapeDepth + 1 }, (_, i) => typeOf(schema, LIMITS.shapeDepth - i));
	return shapes.find((shape) => shape === undefined || shape.length <= LIMITS.shapeChars) ?? shapes.at(-1);
}

function typeOf(schema: unknown, depth = 0, caps: Caps = LIMITS): string | undefined {
	if (!isRecord(schema)) return undefined;
	const choices = (Array.isArray(schema.enum) ? schema.enum : []).filter((value) => typeof value === "string" || typeof value === "number");
	if (choices.length > 0) return [...choices.slice(0, caps.enumValues), ...(choices.length > caps.enumValues ? ["..."] : [])].join("|");
	const type = [schema.type].flat().find((each) => typeof each === "string" && each !== "null");
	if (type === "array") return `${typeOf(schema.items, depth, caps) ?? "any"}[]`;
	const properties = isRecord(schema.properties) && Object.keys(schema.properties).length > 0 ? schema.properties : undefined;
	if (properties && depth > 0 && (type === undefined || type === "object")) return `{${fieldsOf(properties, schema.required, depth - 1, caps)}}`;
	if (type !== undefined) return String(type);
	const options = [schema.anyOf, schema.oneOf].find(Array.isArray) as unknown[] | undefined;
	return options && (options.map((each) => typeOf(each, depth, caps)).find((each) => each !== undefined) ?? "any");
}

/** `name(req*, opt: type)`, with every arg, or with only the required ones when `requiredOnly` is set. `full` shows each type uncapped. */
function toolLabel({ name, parameters }: Schema, requiredOnly = true, full = false): string {
	const { required, properties } = (parameters ?? {}) as { required?: unknown[]; properties?: Json };
	const needed = (Array.isArray(required) ? required : []).filter((arg) => typeof arg === "string");
	const optional = requiredOnly || !isRecord(properties) ? [] : Object.keys(properties).filter((arg) => !needed.includes(arg));
	const args = [...needed.map((arg) => [arg, `${arg}*`]), ...optional.map((arg) => [arg, arg])].map(([arg, label]) => {
		const type = argType(properties?.[arg], full);
		return type === undefined || type === "string" ? label : `${label}: ${type}`;
	});
	return args.length > 0 ? `${bareName(name)}(${args.join(", ")})` : bareName(name);
}

/** The servers the installed `mcpFullSchemaServers` names. */
function fullSchemaServers(): unknown[] {
	const servers = installedValue("mcpFullSchemaServers");
	return Array.isArray(servers) ? servers : [];
}

/** The label the names list shows: every arg with its full type for a server in `full`, else every arg where that fits the label length cap, else only the required ones. */
function listLabel(tool: Schema, full: unknown[]): string {
	if (full.includes(serverOf(tool.name))) return toolLabel(tool, false, true);
	const every = toolLabel(tool, false);
	return every.length <= LIMITS.labelChars ? every : toolLabel(tool);
}

function hintText(tool: Schema): string | undefined {
	const declared = (tool.outputSchema as { properties?: Json } | undefined)?.properties?.structuredContent;
	const result = (declared && Object.keys(declared).length ? argType(declared) : undefined) ?? tool.resultShape;
	const shape = result === undefined ? "" : ` Script result .structuredContent: ${result}`;
	const full = `Schema of ${tool.name}: ${tool.description} Parameters (JSON Schema): ${JSON.stringify(tool.parameters)}${shape}`;
	if (full.length <= LIMITS.noteChars) return full;
	const head = `Schema of ${tool.name}:`;
	const tail = `Required args only, full schema too large: ${toolLabel(tool)}${shape}`;
	const room = LIMITS.noteChars - head.length - tail.length - 2;
	const description = tool.description.length <= room ? tool.description : `${tool.description.slice(0, Math.max(room - 3, 0))}...`;
	const compact = [head, description, tail].filter(Boolean).join(" ");
	return compact.length <= LIMITS.noteChars ? compact : undefined;
}

/** The schema property a wrongly named key most likely meant: one that ends with the same word, else the only required property left unset. */
function meant(key: string, properties: Json, given: Json, required: unknown): string | undefined {
	const unset = Object.keys(properties).filter((name) => !(name in given));
	const lower = key.toLowerCase();
	const alike = unset.filter((name) => lower.endsWith(name.toLowerCase()) || name.toLowerCase().endsWith(lower));
	const needed = unset.filter((name) => Array.isArray(required) && required.includes(name));
	return alike.length === 1 ? alike[0] : alike.length === 0 && needed.length === 1 ? needed[0] : undefined;
}

/** Each argument name, at any depth, that the schema's properties lack, with the name it likely meant. */
function unknownArgs(schema: unknown, value: unknown, path = ""): string[] {
	if (!isRecord(schema)) return [];
	if (Array.isArray(value)) return value.flatMap((item, index) => (schema.type === "array" ? unknownArgs(schema.items, item, `${path}[${index}]`) : []));
	if (!isRecord(value) || !isRecord(schema.properties) || schema.additionalProperties === true || isRecord(schema.additionalProperties)) return [];
	const properties = schema.properties;
	return Object.entries(value).flatMap(([key, each]) => {
		const where = path === "" ? key : `${path}.${key}`;
		if (key in properties) return unknownArgs(properties[key], each, where);
		const right = meant(key, properties, value, schema.required);
		return [`${where} is not an argument${right ? `: use "${right}"` : ` (allowed: ${Object.keys(properties).join(", ")})`}`];
	});
}

/** Each entity of a create call with no non-empty inline relations, where the tool description says relations are required unless the entityType is project. */
function missingRelations(description: string, input: unknown): string[] {
	if (!/non-empty relations inline/.test(description) || !isRecord(input) || !Array.isArray(input.entities)) return [];
	return input.entities.flatMap((entity, index) => {
		if (!isRecord(entity) || entity.entityType === "project" || (Array.isArray(entity.relations) && entity.relations.length > 0)) return [];
		return [`entities[${index}] (${String(entity.name)}) needs non-empty "relations"`];
	});
}

function mentionPosition(prompt: string, tool: Schema, tools: Schema[]): number {
	const find = (name: string) => prompt.search(new RegExp(`(?<![A-Za-z0-9_])${name.replace(/[.*+?^${}()|[\]\\-]/g, "\\$&")}(?![A-Za-z0-9_])`));
	const bare = bareName(tool.name);
	const bareIsUsable = bare.length >= LIMITS.bareName && DISTINCTIVE_NAME.test(bare) && tools.filter((other) => bareName(other.name) === bare).length === 1;
	const found = [find(tool.name), bareIsUsable ? find(bare) : -1].filter((position) => position >= 0);
	return found.length === 0 ? -1 : Math.min(...found);
}

function readCache(): Cache {
	try {
		return JSON.parse(fs.readFileSync(cacheFile(), "utf8"));
	} catch {
		return {};
	}
}

function writeCache(cache: Cache): void {
	try {
		fs.writeFileSync(cacheFile(), JSON.stringify(cache));
	} catch {}
}

function loadCache(live: Schema[]): Cache {
	const saved = readCache();
	const servers = new Set(live.map(({ name }) => serverOf(name)));
	const kept = Object.entries(saved).filter(([name]) => !servers.has(serverOf(name)));
	const seen = live.map(({ name, description, parameters, outputSchema }) => [name, { name, description, parameters: parameters ?? saved[name]?.parameters, outputSchema, resultShape: saved[name]?.resultShape }] as const);
	const next = Object.fromEntries([...kept, ...seen]);
	if (JSON.stringify(saved) !== JSON.stringify(next)) writeCache(next);
	return next;
}

const newState = () => ({ listed: new Set<string>(), seen: new Set<string>(), pending: new Map<string, string[]>() });
type Entry = { type: string; id: string; customType?: string; content?: unknown; firstKeptEntryId?: string };

/** State holding the names and notes the branch kept since its last compaction already sent. */
function sentState(ctx: ExtensionContext, live: Schema[]): ReturnType<typeof newState> {
	const branch = branchOf(ctx.sessionManager) as readonly Entry[];
	const compaction = [...branch].reverse().find((entry) => entry.type === "compaction");
	const kept = compaction ? branch.slice(Math.max(0, branch.findIndex((entry) => entry.id === compaction.firstKeptEntryId))) : branch;
	const sent = kept.flatMap((entry) => (entry.type === "custom_message" && entry.customType === MESSAGE_TYPE && typeof entry.content === "string" ? [entry.content] : []));
	const lines = sent.flatMap((content) => content.split("\n"));
	const cache = loadCache(live);
	const state = newState();
	const full = fullSchemaServers();
	for (const tool of live) {
		const line = lines.find((each) => each.startsWith(`${serverOf(tool.name)}: `));
		if (line && cache[tool.name] && `, ${line.slice(line.indexOf(": ") + 2)}, `.includes(`, ${listLabel(cache[tool.name], full)}, `)) state.listed.add(tool.name);
		if (sent.some((content) => content.includes(`Schema of ${tool.name}:`))) state.seen.add(tool.name);
	}
	return state;
}

function learnShape(live: Schema[], name: string, shape: string): void {
	const cache = loadCache(live);
	if (cache[name] && (cache[name].resultShape?.length ?? 0) < shape.length) writeCache({ ...cache, [name]: { ...cache[name], resultShape: shape } });
}

/** Each problem with the arguments of a scripted call to the tool. */
function wrongArgs(live: Schema | undefined, sent: unknown): string[] {
	if (!live) return [];
	return [...unknownArgs(live.parameters, sent), ...missingRelations(live.description, sent)];
}

/** Keeps each scripted MCP call's arguments as the caller sent them, as a hook may add arguments to the call input in place before the argument check runs. Returns a function that gives the sent arguments of a call, else its current input. */
function trackSentArgs(pi: ExtensionAPI): (toolCallId: string, input: unknown) => unknown {
	const sentArgs = new Map<string, unknown>();
	pi.on("tool_execution_start", ({ toolName, toolCallId, parentToolCallId: parent, args }) => {
		if (parent !== undefined && serverOf(toolName)) sentArgs.set(toolCallId, structuredClone(args));
	});
	pi.on("tool_execution_end", ({ toolCallId }) => void sentArgs.delete(toolCallId));
	return (toolCallId, input) => (sentArgs.has(toolCallId) ? sentArgs.get(toolCallId) : input);
}

function blockReason(toolName: string, wrong: string[], seen: Set<string>, tools: Schema[]): string {
	const live = seen.has(toolName) ? undefined : tools.find(({ name }) => name === toolName);
	const schema = live && hintText(live);
	seen.add(toolName);
	return `${toolName}: ${wrong.join("; ")}. Fix the arguments and retry.${schema ? ` ${schema}` : ""}`;
}

export default function (pi: ExtensionAPI) {
	let state = newState();
	const liveTools = () => (pi.getAllTools() as Schema[]).filter(({ name }) => serverOf(name) !== undefined);
	pi.on("session_start", (_event, ctx) => void (state = sentState(ctx, liveTools())));
	const sentFor = trackSentArgs(pi);
	pi.on("tool_call", ({ toolName, toolCallId, parentToolCallId: parent, input }) => {
		const wrong = parent !== undefined && !isForwarded(parent, toolName, input) && serverOf(toolName) ? wrongArgs(liveTools().find(({ name }) => name === toolName), sentFor(toolCallId, input)) : [];
		if (wrong.length > 0) return { block: true, reason: blockReason(toolName, wrong, state.seen, liveTools()) };
		const tool = parent !== undefined && serverOf(toolName) && !state.seen.has(toolName) && !pi.getActiveTools().includes(toolName) ? loadCache(liveTools())[toolName] : undefined;
		const text = tool && hintText(tool);
		if (parent !== undefined && text !== undefined) state.pending.set(parent, [...(state.pending.get(parent) ?? []), text]);
		state.seen.add(toolName);
		return undefined;
	});
	pi.on("tool_result", (event) => {
		const hints = state.pending.get(event.toolCallId);
		state.pending.delete(event.toolCallId);
		const server = event.structuredContent;
		const scripted = event.parentToolCallId !== undefined && serverOf(event.toolName) !== undefined && isRecord(server) && Array.isArray(server.content) ? server : undefined;
		const next = scripted && scriptValue(scripted);
		const shape = event.isError ? undefined : resultShape((next ?? scripted)?.structuredContent);
		if (shape) learnShape(liveTools(), event.toolName, shape);
		if (!next && !hints) return undefined;
		return { ...(next && { structuredContent: next as typeof event.structuredContent }), ...(hints && { content: [...event.content, { type: "text" as const, text: hints.join("\n\n") }] }) };
	});
	pi.on("message_end", ({ message }) => {
		const name = message.role === "toolResult" && message.isError ? message.toolName : "";
		if (!liveTools().some((each) => each.name === name && (each.exposure === "codemode" || each.exposure === "deferred"))) return undefined;
		return { message: { ...message, content: [{ type: "text" as const, text: `Tool ${name} is callable only in codemode: call await tools.${name}(args) inside a codemode script.` }] } };
	});
	pi.on("before_agent_start", (event) => {
		if (!("prompt" in event)) return undefined;
		const live = liveTools();
		const cache = loadCache(live);
		const declared = new Set(pi.getActiveTools());
		const unlisted = live.filter(({ name }) => !declared.has(name) && !state.listed.has(name)).map(({ name }) => cache[name]);
		unlisted.forEach(({ name }) => state.listed.add(name));
		const prompt = event.prompt.replace(CODE_FENCE, "");
		const tools = Object.values(cache);
		const noted = tools
			.filter(({ name }) => !declared.has(name) && !state.seen.has(name))
			.map((tool) => ({ tool, position: mentionPosition(prompt, tool, tools) }))
			.filter(({ position }) => position >= 0)
			.sort((a, b) => a.position - b.position)
			.map(({ tool }) => ({ name: tool.name, text: hintText(tool) }))
			.filter(({ text }) => text !== undefined)
			.slice(0, LIMITS.notes);
		noted.forEach(({ name }) => state.seen.add(name));
		const servers = new Map<string, string[]>();
		const full = fullSchemaServers();
		unlisted.forEach((tool) => servers.set(serverOf(tool.name)!, [...(servers.get(serverOf(tool.name)!) ?? []), listLabel(tool, full)]));
		const names = servers.size > 0 ? [["MCP tools, callable ONLY in codemode as tools.mcp__<server>__<tool>(args), never directly:", ...[...servers].map(([server, labels]) => `${server}: ${labels.join(", ")}`)].join("\n")] : [];
		const content = [...names, ...noted.map(({ text }) => text)].join("\n\n");
		return content === "" ? undefined : { message: { customType: MESSAGE_TYPE, content, display: false } };
	});
}
