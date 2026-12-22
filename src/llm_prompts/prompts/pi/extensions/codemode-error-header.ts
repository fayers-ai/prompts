// Puts the first error line of a failed codemode script into the result header,
// and makes an MCP call whose result has isError reject with the result's text.
// Features: mcp-error-rejects
// Env: PI_CONTEXT_CHILD (a delegate's handshake, whose role names why a missing tool is blocked)
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { decide, readHandshake, withReadMcp } from "./pi-context/roles.ts";

const FAILED_HEADER = "Script failed";
const ERROR_MARKER = "Script error:";
const OBJECT_PRINTED = "[object Object]";
const STRING_CALL = String.raw`\s*\.\s*(?:startsWith|endsWith|includes|match|test|split|trim|replace|slice|indexOf|substring|toLowerCase|toUpperCase)\b`;
const ARRAY_CALL = String.raw`\.\s*(?:map|filter|forEach|find|some|every|reduce|flatMap)\s*\(`;
const ITEM_HINT = "Hint: ALL_TOOLS items are { name, description }: read $1.name";
const HINTS = [
	{ error: /invalid redefinition of/, code: /\b(?:const|let|var)\s+tools\b/, hint: "Hint: `tools` is reserved in codemode scripts - do not declare a variable named `tools`." },
	{ error: /^ReferenceError: process is not defined/, hint: "Hint: the sandbox has no `process` global: run tools.bash (for example `printenv NAME`) to read the environment" },
	{ error: /^ReferenceError: mcp__\w+ is not defined/, hint: "Hint: MCP tools are not globals: call tools.mcp__<server>__<tool>(args), with two underscores between the server and the tool" },
	{ error: /^TypeError: .*of undefined/, code: /\.structuredContent\b/, hint: "Hint: this result is text: read r.content[0].text" },
	{ error: /^TypeError: .*of undefined/, code: /\btools\.mcp__/, hint: "Hint: an MCP result field was undefined: return Object.keys(r) or the raw text first, and read the field the result really has (api(\"<server>.<tool>\") shows the result shape)" },
	{ error: /^TypeError: .*not a function/, code: new RegExp(String.raw`\bALL_TOOLS\s*\.\s*\w+\(\s*\(?\s*(\w+)\s*\)?\s*=>\s*(?:\{[^}]*?)?\b\1` + STRING_CALL), hint: ITEM_HINT },
	{ error: /^TypeError: .*not a function/, code: new RegExp(String.raw`\bfor\s*\(\s*(?:const|let|var)\s+(\w+)\s+of\s+ALL_TOOLS\s*\)[^}]*?\b\1` + STRING_CALL), hint: ITEM_HINT },
	{ error: /^TypeError: .*not a function/, code: new RegExp(String.raw`(?:\b(\w+)\s*=\s*await\s+tools\.mcp__\w+\([^;]*?\)[\s\S]*?\b\1|\(\s*await\s+tools\.mcp__\w+\([^;\n]*?\)\s*\))` + STRING_CALL), hint: "Hint: an MCP result is an object, not a string: read its fields, or JSON.stringify it first" },
	{ error: /^TypeError: .*not a function/, code: new RegExp(String.raw`(?:\b(\w+)\s*=\s*await\s+tools\.mcp__\w+\([^;]*?\)[\s\S]*?\b\1|\.structuredContent\b)[^;]*?` + ARRAY_CALL), hint: "Hint: an MCP result field is an object, not an array: return Object.keys(field) or the field itself first, and read the shape it really has (api(\"<server>.<tool>\") shows the result shape)" },
	{ error: /^TypeError: .*not a function/, code: /\btools\.mcp__\w+\.\w+\s*\(/, hint: "Hint: call an MCP tool as tools.mcp__<server>__<tool>(args), with two underscores between the server and the tool" },
	{ error: /^Error: Target entity .* not found/, code: /\btools\.mcp__memory__create_entities\b/, hint: "Hint: a relation target does not exist: search_nodes for the feature/ name, or create it in the same call" },
	{ error: /^Error: Entity type .* requires at least one relation/, code: /\btools\.mcp__memory__create_entities\b/, hint: "Hint: pass relations inline on each entity in create_entities - a later create_relations cannot fix it. Every type but project needs one: task implements feature/<project>/<capability> (search_nodes for it first), feature part-of project/<project>, pattern, knowledge and user-preferences used-in project/<project>" },
	{ error: /^Error: Entity .* already exists in project/, code: /\btools\.mcp__memory__create_entities\b/, hint: "Hint: one existing name fails the whole batch: search_nodes first, then add_observations to existing entities and create only the new ones" },
	{ error: /^Error: Validation failed for tool "mcp__memory__create_entities"/, detail: /\bprovenance: unknown field/, hint: "Hint: provenance is a field of each entity in create_entities, not of the call: put it inside each object in entities" },
	{ error: /^Error: .*\bnot found\b/i, code: /\btools\.mcp__/, hint: "Hint: take each name or ID from a search or list result, or the server's list or tools command - never guess it" },
	{ error: /MCP request timed out/, hint: "Hint: MCP call timed out: retry it inside this script (loop with a short backoff), not in a new turn" },
];

const OPTIONS_PREFIX = "// @options:";
const DIRECTIVE_PROLOGUE = /^(?:\s*(?:\/\/[^\n]*\n\s*)*(?:"(?:[^"\\\n]|\\.)*"|'(?:[^'\\\n]|\\.)*')[ \t]*;)*/;
const MCP_REJECT = 'async(a)=>{const r=await f.call(t,a);if(r?.isError!==true)return r;throw new Error((r.content??[]).filter(c=>c.text).map(c=>c.text).join("\\n")||p+" failed")}';
const MCP_WRAP = `w=(f,p)=>typeof f!=="function"?f:p in t?${MCP_REJECT}:new Proxy(()=>{},{get:(_,k)=>typeof k==="string"?w(f[k],p+"__"+k):f[k],apply:(_,s,a)=>f.apply(s,a)})`;
export const SHADOW_TOOLS = `;const tools=new Proxy({},{has:(_,p)=>p in globalThis.tools,ownKeys:()=>Reflect.ownKeys(globalThis.tools),getOwnPropertyDescriptor:(_,p)=>{const d=Reflect.getOwnPropertyDescriptor(globalThis.tools,p);return d&&{...d,configurable:true}},get:(_,p)=>{const t=globalThis.tools,${MCP_WRAP};return typeof p==="string"&&p.startsWith("mcp__")?w(t[p],p):t[p]}});`;

type Block = { type: string; text?: string };
type Schema = { type?: string; items?: Schema; anyOf?: Schema[]; oneOf?: Schema[]; properties?: Record<string, Schema>; required?: string[] };
const SHAPE_DEPTH = 3;
type ToolInfo = { name: string; parameters?: { properties?: Record<string, Schema>; required?: string[] } };

/** The type of a schema, expanding object fields as `{name*, other: type}` (`*` marks a required field) to SHAPE_DEPTH levels. */
function typeName(schema: Schema | undefined, depth = SHAPE_DEPTH): string | undefined {
	const union = (schema?.anyOf ?? schema?.oneOf)?.map((each) => typeName(each, depth)).filter(Boolean).join(" | ");
	if (union) return union;
	if (schema?.type === "array") return `${typeName(schema.items, depth) ?? "unknown"}[]`;
	const fields = Object.entries(schema?.properties ?? {});
	if (depth <= 0 || fields.length === 0 || (schema?.type !== undefined && schema.type !== "object")) return schema?.type;
	const needed = new Set(schema?.required ?? []);
	return `{${fields.map(([key, field]) => [needed.has(key) ? `${key}*` : key, typeName(field, depth - 1)].filter((part, i) => i === 0 || (part && part !== "string")).join(": ")).join(", ")}}`;
}

export function prependToScript(code: string, snippet: string): string {
	const lines = code.split("\n");
	const bodyStart = lines[0].trimStart().startsWith(OPTIONS_PREFIX) ? lines[0].length + 1 : 0;
	const misplacedOptions = lines.slice(1).some((line) => line.trimStart().startsWith(OPTIONS_PREFIX));
	if (misplacedOptions || bodyStart >= code.length) return code;
	const insertAt = bodyStart + (DIRECTIVE_PROLOGUE.exec(code.slice(bodyStart))?.[0].length ?? 0);
	return code.slice(0, insertAt) + snippet + code.slice(insertAt);
}

function errorLines(content: Block[]): string[] {
	const lines = content.flatMap((block) => (block.type === "text" ? (block.text ?? "").split("\n") : []));
	const marker = lines.lastIndexOf(ERROR_MARKER);
	return marker < 0 ? [] : lines.slice(marker + 1);
}

function firstErrorLine(content: Block[]): string | undefined {
	return errorLines(content).find((line) => line.trim() !== "")?.trim();
}

function words(name: string): Set<string> {
	return new Set(name.replace(/([a-z])([A-Z])/g, "$1_$2").toLowerCase().split(/_+/).filter((word) => word && word !== "mcp"));
}

function closestTools(missing: string, names: Set<string>): string[] {
	const wanted = words(missing);
	return [...names]
		.map((name) => [name, [...words(name)].filter((word) => wanted.has(word)).length] as const)
		.filter(([, score]) => score > 0)
		.sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
		.slice(0, 3)
		.map(([name]) => name);
}

function missingToolHint(error: string, code: unknown, tools: ToolInfo[]): string[] {
	const reported = /^TypeError: tools\.(\w+) does not exist/.exec(error)?.[1];
	if (!reported && !/^TypeError: .*not a function/.test(error)) return [];
	const names = new Set(tools.map((tool) => tool.name));
	if (reported && names.has(reported) && !reported.startsWith("mcp__")) return [`Hint: ${reported} is a top-level tool: call it as a top-level tool, not inside codemode.`];
	const missing = reported ?? (typeof code === "string" ? [...code.matchAll(/\btools\.(\w+)\s*\(/g)].map((match) => match[1]).find((name) => !names.has(name)) : undefined);
	if (!missing) return [];
	const scope = /^mcp__.+?__/.exec(missing)?.[0] ?? "";
	const available = [...names].filter((name) => (scope ? name.startsWith(scope) : !name.startsWith("mcp__"))).sort();
	const child = process.env.PI_CONTEXT_CHILD ? readHandshake(process.env.PI_CONTEXT_CHILD) : undefined;
	const blocked = child && decide(withReadMcp(child.role, child.readMcp), missing, {});
	if (blocked) return [`Hint: tools.${missing} does not exist here: ${blocked.reason}`];
	const closest = closestTools(missing, names);
	const didYouMean = closest.length > 0 ? ` Closest: ${closest.join(", ")}.` : "";
	return [`Hint: tools.${missing} does not exist.${didYouMean} Available${scope ? ` ${scope}*` : ""}: ${available.join(", ") || "none"}. Use api("<server>") to list a server's tools.`];
}

function hintsFor(error: string, code: unknown, tools: ToolInfo[], detail: string): string[] {
	const name = /Validation failed for tool "([^"]+)"/.exec(error)?.[1];
	const { properties = {}, required = [] } = tools.find((tool) => tool.name === name)?.parameters ?? {};
	const args = Object.entries(properties).map(([arg, schema]) => [arg, typeName(schema)].filter(Boolean).join(": "));
	const argsHint = args.length > 0 ? [`Hint: ${name!.replace(/^mcp__.+?__/, "")} args: ${args.join(", ")}${required.length > 0 ? ` (required: ${required.join(", ")})` : ""}`] : [];
	const hints = HINTS.flatMap(({ error: pattern, code: codePattern, detail: detailPattern, hint }) => {
		const found = typeof code === "string" ? codePattern?.exec(code) : undefined;
		return pattern.test(error) && (!codePattern || found) && (!detailPattern || detailPattern.test(detail)) ? [hint.replace("$1", found?.[1] ?? "")] : [];
	});
	return [...argsHint, ...new Set(hints), ...missingToolHint(error, code, tools)];
}

export default function (pi: ExtensionAPI) {
	pi.on("tool_call", (event) => {
		if (event.toolName !== "codemode" || typeof event.input.code !== "string") return;
		event.input.code = prependToScript(event.input.code, SHADOW_TOOLS);
	});
	pi.on("tool_result", (event) => {
		if (event.toolName !== "codemode") return;
		const [header, ...rest] = event.content as Block[];
		const [title, ...headerRest] = (header?.text ?? "").split("\n");
		const error = event.isError ? firstErrorLine(event.content as Block[]) : undefined;
		const printed = !event.isError && title === "Script completed" && rest.some((block) => block.text?.includes(OBJECT_PRINTED));
		const lines = error && title === FAILED_HEADER ? [`${title}: ${error}`, ...hintsFor(error, event.input.code, pi.getAllTools() as ToolInfo[], errorLines(event.content as Block[]).join("\n"))] : printed ? [title, `Hint: a value printed as ${OBJECT_PRINTED}: read its fields or JSON.stringify it`] : undefined;
		if (header?.type !== "text" || !lines) return;
		return { content: [{ ...header, text: [...lines, ...headerRest].join("\n") }, ...rest] as typeof event.content };
	});
}
