import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { test } from "vitest";
import vm from "node:vm";
import { loadExtension } from "./helpers.ts";

const text = (value: string) => ({ type: "text", text: value });
const failed = (output: string, toolName = "codemode") => ({
	toolName,
	isError: true,
	input: { code: "return 1" },
	content: [text("Script failed\nWall time 0.1 seconds\nOutput:\n"), text(output)],
});
const ext = await loadExtension("codemode-error-header");

test("failed header carries the first error line", async () => {
	const error = `Error: ${"x".repeat(500)}`;
	const output = `partial output\n\nScript error:\n${error}\n    at <anonymous> (codemode.js:1:39)`;
	const result = await ext.fire("tool_result", failed(output));
	assert.equal(result.content[0].text, `Script failed: ${error}\nWall time 0.1 seconds\nOutput:\n`);
	assert.deepEqual(result.content.slice(1), failed(output).content.slice(1));
});

test("everything else is left alone", async () => {
	const events = [
		{ toolName: "codemode", isError: false, content: [text("Script completed\nOutput:\n"), text("2")] },
		{ toolName: "codemode", isError: true, content: [text("Script failed\nOutput:\n")] },
		{ toolName: "codemode", isError: true, content: [text("Invalid options")] },
		failed("Script error:\nError: nope", "bash"),
	];
	for (const event of events) assert.equal(await ext.fire("tool_result", event), undefined);
});

const namespace = (impl: Record<string, unknown>, prefix: string) => {
	const members = Object.entries(impl).filter(([name]) => name.startsWith(`${prefix}__`)).map(([name, fn]) => [name.slice(prefix.length + 2), fn]);
	return members.length > 0 ? Object.freeze(Object.assign(() => {}, Object.fromEntries(members))) : undefined;
};
const guard = (impl: Record<string, unknown>) => new Proxy(Object.freeze(impl), { get: (t, p) => (p in t ? t[p as string] : (namespace(t, String(p)) ?? assert.fail(`tools.${String(p)} does not exist`))) });
async function runScript(code: string, impl: Record<string, unknown>): Promise<unknown> {
	const context = vm.createContext({});
	Object.defineProperty(context, "tools", { value: guard(impl), enumerable: true });
	const input = { code };
	await ext.fire("tool_call", { toolName: "codemode", input });
	return JSON.parse(JSON.stringify(await vm.runInContext(`(async function(){${input.code}\n})()`, context)));
}
const ret = "return ['real' in tools, Object.keys(tools), await tools.real(1), await (async () => tools.nope)().catch(e => e.message)]";
for (const [label, code] of [
	["after options and directive prologue", `// @options: {"timeout_ms": 1}\n// note\n"use strict";\nif (this) throw Error("sloppy")\n${ret}`],
	["after a string statement continued onto the next line", `"ab"\n[0].toUpperCase()\n${ret}`],
]) {
	test(`a script keeps the real tools: ${label}`, async () => {
		assert.deepEqual(await runScript(code, { real: async (x: number) => x }), [true, ["real"], 1, "tools.nope does not exist"]);
	});
}

test("an MCP result with isError rejects with its text", async () => {
	const mcp = async (isError: boolean) => ({ isError, content: [text("Entity 'x' not found")] });
	const code = "return (await Promise.allSettled([tools.mcp__m__get(true), tools.mcp__m__get(false)])).map(r => r.reason?.message ?? r.value)";
	assert.deepEqual(await runScript(code, { mcp__m__get: mcp }), ["Entity 'x' not found", await mcp(false)]);
});

test("an MCP call through its namespace calls the tool", async () => {
	const mcp = async (isError: boolean) => ({ isError, content: [text("Entity 'x' not found")] });
	const code = "return (await Promise.allSettled([tools.mcp__m.get(true), tools.mcp__m.get(false)])).map(r => r.reason?.message ?? r.value)";
	assert.deepEqual(await runScript(code, { mcp__m__get: mcp }), ["Entity 'x' not found", await mcp(false)]);
});

const UNDEFINED_READ = "TypeError: Cannot read properties of undefined (reading 'slice')";
const READ_ACTIONS = { name: "mcp__docs__ReadActions", parameters: { properties: { action: { type: "string" }, stage: { anyOf: [{ type: "string" }, { type: "array", items: { type: "string" } }] }, mode: {}, ids: { type: "array", items: { type: "string" } } }, required: ["action"] } };
const VALIDATION = 'Error: Validation failed for tool "mcp__docs__ReadActions":\n  - stage: bad';

for (const [label, output, code, hint, tools = []] of [
	["redefinition", "Script error:\nSyntaxError: invalid redefinition of lexical identifier", "const tools = ALL_TOOLS", "`tools` is reserved"],
	["process-undefined", "Script error:\nReferenceError: process is not defined", "return process.env.HOME", "no `process` global: run tools.bash"],
	["mcp-timeout", "Script error:\nError: MCP request timed out", "", "MCP call timed out"],
	["structured-content-read", `Script error:\n${UNDEFINED_READ}`, "return r.structuredContent.slice(0, 5)", "read r.content[0].text"],
	["mcp-undefined-field", `Script error:\n${UNDEFINED_READ}`, "const r = await tools.mcp__srv__search({}); return r.items.slice(0, 5)", "an MCP result field was undefined"],
	["mcp-not-a-function", "Script error:\nTypeError: not a function", "return (await tools.mcp__srv__search({})).split('\n')", "an MCP result is an object"],
	["mcp-array-method-not-a-function", "Script error:\nTypeError: not a function", "const j = await tools.mcp__memory__search_all_projects({}); return (j.entities || j.results).map((e) => e.name)", "an MCP result field is an object", [{ name: "mcp__memory__search_all_projects" }]],
	["mcp-array-method-with-unrelated-string-method", "Script error:\nTypeError: not a function", "const j = await tools.mcp__memory__search_all_projects({}); const ok = names.includes('a'); return (j.entities || j.results).map((e) => e.name)", "an MCP result field is an object", [{ name: "mcp__memory__search_all_projects" }]],
	["mcp-paren-spans-newline", "Script error:\nTypeError: not a function", "const a = await tools.mcp__memory__search_all_projects({})\nconst b = foo(bar(x)).trim()", undefined, [{ name: "mcp__memory__search_all_projects" }]],
	["mcp-slice-not-a-function", "Script error:\nTypeError: not a function", "const r = await tools.mcp__memory__search_all_projects({}); return r.slice(0, 5)", "an MCP result is an object", [{ name: "mcp__memory__search_all_projects" }]],
	["mcp-endswith-not-a-function", "Script error:\nTypeError: not a function", "const r = await tools.mcp__memory__search_all_projects({}); return r.endsWith(\"x\")", "an MCP result is an object", [{ name: "mcp__memory__search_all_projects" }]],
	["mcp-structured-field-array-method", "Script error:\nTypeError: not a function", "const r = await tools.mcp__memory__search_all_projects({}); return r.structuredContent.results.filter((e) => e.name)", "an MCP result field is an object", [{ name: "mcp__memory__search_all_projects" }]],
	["mcp-dotted-call", "Script error:\nTypeError: not a function", "return await tools.mcp__memory.search_nodes({})", "tools.mcp__<server>__<tool>"],
	["mcp-bare-namespace", "Script error:\nReferenceError: mcp__memory is not defined", "return await mcp__memory.search_nodes({})", "tools.mcp__<server>__<tool>"],
	["other-reference-error", "Script error:\nReferenceError: foo is not defined", "return foo"],
	["mcp-not-found", "Script error:\nError: Entity 'task/x' not found in project p", "await tools.mcp__memory__get_entity_with_relations({})", "a search or list result"],
	["memory-needs-relation", "Script error:\nError: Entity type 'task' requires at least one relation. Only ['project'] are exempt.", "await tools.mcp__memory__create_entities({})", "pass relations inline on each entity"],
	["memory-exists", "Script error:\nError: Entity 'task/x' already exists in project 'p'. create_entities only creates new entities", "await tools.mcp__memory__create_entities({})", "search_nodes first, then add_observations"],
	["memory-missing-target", "Script error:\nError: Target entity 'feature/afk-mode' not found in project p", "await tools.mcp__memory__create_entities({})", "search_nodes for the feature/ name, or create it in the same call"],
	["other-error", `Script error:\nError: boom`, "return r.structuredContent.id"],
	["validation-known-tool", `Script error:\n${VALIDATION}`, "", "ReadActions args: action: string, stage: string | string[], mode, ids: string[] (required: action)", [READ_ACTIONS]],
	["object-printed", "a :: [object Object]", "", "a value printed as [object Object]"],
] as [string, string, string, string?, object[]?][]) {
	test(`a codemode result gets the matching hint: ${label}`, async () => {
		ext.pi.allTools = tools as typeof ext.pi.allTools;
		const isError = output.startsWith("Script error:");
		const header = `${isError ? "Script failed" : "Script completed"}\nWall time 0.1 seconds\nOutput:\n`;
		const event = { toolName: "codemode", isError, input: { code }, content: [text(header), text(output)] };
		const lines = (await ext.fire("tool_result", event))?.content[0].text.split("\n");
		assert.ok(lines?.[1].startsWith("Hint:") ? lines[1].includes(hint ?? "\0") : hint === undefined);
	});
}

test("a call to a missing tool names it and lists the tools of its server", async () => {
	ext.pi.allTools = [{ name: "mcp__memory__search_nodes" }, { name: "mcp__memory__create_entities" }, { name: "mcp__slack__search" }] as typeof ext.pi.allTools;
	const input = { code: "await tools.mcp__memory__find({})" };
	const event = { toolName: "codemode", isError: true, input, content: [text("Script failed\nOutput:\n"), text("Script error:\nTypeError: not a function")] };
	const hints = (await ext.fire("tool_result", event))?.content[0].text.split("\n").filter((line: string) => line.startsWith("Hint:"));
	assert.ok(hints.includes("Hint: tools.mcp__memory__find does not exist. Closest: mcp__memory__create_entities, mcp__memory__search_nodes. Available mcp__memory__*: mcp__memory__create_entities, mcp__memory__search_nodes. Use api(\"<server>\") to list a server's tools."));
});

test("a call to a tool name with no server prefix names the closest real tool", async () => {
	ext.pi.allTools = [{ name: "mcp__memory__search_nodes" }, { name: "mcp__slack__search" }, { name: "codemode" }] as typeof ext.pi.allTools;
	const input = { code: "await tools.memory_search({})" };
	const event = { toolName: "codemode", isError: true, input, content: [text("Script failed\nOutput:\n"), text("Script error:\nTypeError: not a function")] };
	const hints = (await ext.fire("tool_result", event))?.content[0].text.split("\n").filter((line: string) => line.startsWith("Hint:"));
	assert.ok(hints.some((line: string) => line.includes("Closest: mcp__memory__search_nodes, mcp__slack__search.")));
});

test("a delegate's call to a tool its role blocks says the role blocks it", async (t) => {
	const handshake = path.join(fs.mkdtempSync(path.join(os.tmpdir(), "hs-")), "handshake.json");
	fs.writeFileSync(handshake, JSON.stringify({ role: "reader" }));
	process.env.PI_CONTEXT_CHILD = handshake;
	t.onTestFinished(() => void delete process.env.PI_CONTEXT_CHILD);
	ext.pi.allTools = [{ name: "mcp__memory__add_observations" }] as typeof ext.pi.allTools;
	const input = { code: "await tools.mcp__memory__create_entities({})" };
	const event = { toolName: "codemode", isError: true, input, content: [text("Script failed\nOutput:\n"), text("Script error:\nTypeError: not a function")] };
	const hints = (await ext.fire("tool_result", event))?.content[0].text.split("\n").filter((line: string) => line.startsWith("Hint:"));
	assert.ok(hints.includes("Hint: tools.mcp__memory__create_entities does not exist here: role reader may not use mcp__memory__create_entities"));
});

for (const [label, code, item] of [
	["arrow callback", "const n = ALL_TOOLS.filter(n => n.startsWith('mcp__memory__'));", "n"],
	["block callback", "ALL_TOOLS.filter((t) => { const p = 'mcp__'; return t.startsWith(p); });", "t"],
	["for-of loop", "for (const tool of ALL_TOOLS) { if (tool.includes('memory')) out.push(tool); }", "tool"],
]) {
	test(`a string method on an ALL_TOOLS item gets the ALL_TOOLS hint: ${label}`, async () => {
		ext.pi.allTools = [{ name: "mcp__memory__search_nodes" }] as typeof ext.pi.allTools;
		const input = { code: `${code}\nawait tools.mcp__memory__search_nodes({})` };
		const event = { toolName: "codemode", isError: true, input, content: [text("Script failed\nOutput:\n"), text("Script error:\nTypeError: not a function")] };
		const hints = (await ext.fire("tool_result", event))?.content[0].text.split("\n").filter((line: string) => line.startsWith("Hint:"));
		assert.deepEqual(hints, [`Hint: ALL_TOOLS items are { name, description }: read ${item}.name`]);
	});
}

test("a validation hint shows the nested shape of an object arg, with required fields marked", async () => {
	const relation = { type: "object", properties: { target: { type: "string" }, type: { type: "string" } }, required: ["target", "type"] };
	const entity = { type: "object", properties: { name: { type: "string" }, relations: { type: "array", items: relation } }, required: ["name"] };
	ext.pi.allTools = [{ name: "mcp__memory__create_entities", parameters: { properties: { entities: { type: "array", items: entity }, scope: { type: "object" } }, required: ["entities"] } }] as typeof ext.pi.allTools;
	const output = 'Script error:\nError: Validation failed for tool "mcp__memory__create_entities":\n  - entities: bad';
	const event = { toolName: "codemode", isError: true, input: { code: "" }, content: [text("Script failed\nOutput:\n"), text(output)] };
	const line = (await ext.fire("tool_result", event))?.content[0].text.split("\n").find((each: string) => each.startsWith("Hint:"));
	assert.equal(line, "Hint: create_entities args: entities: {name*, relations: {target*, type*}[]}[], scope: object (required: entities)");
});


test("a create_entities validation error naming provenance says it goes on each entity", async () => {
	ext.pi.allTools = [{ name: "mcp__memory__create_entities" }] as typeof ext.pi.allTools;
	const output = 'Script error:\nError: Validation failed for tool "mcp__memory__create_entities":\n  - provenance: unknown field';
	const event = { toolName: "codemode", isError: true, input: { code: "await tools.mcp__memory__create_entities({ project: 'p', provenance: 'user', entities: [] })" }, content: [text("Script failed\nOutput:\n"), text(output)] };
	const hints = (await ext.fire("tool_result", event))?.content[0].text.split("\n").filter((line: string) => line.startsWith("Hint:"));
	assert.deepEqual(hints, ["Hint: provenance is a field of each entity in create_entities, not of the call: put it inside each object in entities"]);
});

test("a codemode call to a top-level tool says to call it outside codemode", async () => {
	ext.pi.allTools = [{ name: "ask_user" }, { name: "mcp__memory__search_nodes" }] as typeof ext.pi.allTools;
	const event = { toolName: "codemode", isError: true, input: { code: "await tools.ask_user({})" }, content: [text("Script failed\nOutput:\n"), text("Script error:\nTypeError: tools.ask_user does not exist")] };
	const hints = (await ext.fire("tool_result", event))?.content[0].text.split("\n").filter((line: string) => line.startsWith("Hint:"));
	assert.deepEqual(hints, ["Hint: ask_user is a top-level tool: call it as a top-level tool, not inside codemode."]);
});
