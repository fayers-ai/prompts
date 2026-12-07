import assert from "node:assert/strict";
import { describe, test } from "node:test";
import { loadExtension } from "../helpers.ts";

const SERVICES = Symbol.for("@gotgenes/pi-permission-system:session-services");

type Tool = { name: string; annotations?: { readOnlyHint?: boolean } };

async function start({ tools = [] as Tool[], deny = undefined as unknown } = {}) {
	const ext = await loadExtension("read-mcp/index");
	const handlers: Record<string, ((payload: any) => unknown)[]> = {};
	const register = (name: string, handler: any) => (handlers[name] ??= []).push(handler);
	const authorizers = new Map<string, (details: unknown) => Promise<{ kind: string }>>();
	(globalThis as any)[SERVICES] = new Map([["sess", { registerAuthorizer: (name: string, fn: any) => (authorizers.set(name, fn), () => undefined) }]]);
	ext.module.default({
		events: { on: register },
		on: register,
		getAllTools: () => tools,
		getSettings: () => (deny === undefined ? {} : { llmPrompts: { permissions: { readMcpDeny: deny } } }),
	});
	for (const handler of handlers["permissions:ready"] ?? []) await handler({ sessionId: "sess" });
	const ask = (toolName: string, kind = "mcp") => authorizers.get("read-mcp")!({ requestId: "r", payload: { kind, request: { toolName } } });
	const verdict = async (toolName: string, kind?: string) => (await ask(toolName, kind)).kind;
	return { verdict };
}

describe("read-mcp authorizer", () => {
	test("allows an MCP ask for a read-named tool", async () => {
		const { verdict } = await start();
		for (const tool of ["mcp__ci__GetPipelineHealth", "mcp__mail__read_message", "mcp__docs__search", "mcp__team__list_members", "mcp__infra__DescribeStack"]) {
			assert.equal(await verdict(tool), "allow", tool);
		}
	});

	test("trusts readOnlyHint over the name", async () => {
		const { verdict } = await start({ tools: [{ name: "mcp__kb__lookup", annotations: { readOnlyHint: true } }, { name: "mcp__kb__get_and_mutate", annotations: { readOnlyHint: false } }] });
		assert.equal(await verdict("mcp__kb__lookup"), "allow");
		assert.equal(await verdict("mcp__kb__get_and_mutate"), "defer");
	});

	test("defers on state words, write names, run prefixes and non-read names", async () => {
		const { verdict } = await start();
		for (const tool of ["mcp__ci__GetAndDeleteBuild", "mcp__mail__list_send", "mcp__docs__ReadWriteActions", "mcp__docs__write_list", "mcp__ci__RunGetReport", "mcp__ci__CheckoutChange", "mcp__ci__Workspace"]) {
			assert.equal(await verdict(tool), "defer", tool);
		}
	});

	test("defers on a tool a readMcpDeny glob matches", async () => {
		const { verdict } = await start({ deny: ["mcp__mail__*", "mcp__chat__get_messages"] });
		assert.equal(await verdict("mcp__mail__read_message"), "defer");
		assert.equal(await verdict("mcp__chat__get_messages"), "defer");
		assert.equal(await verdict("mcp__chat__get_status"), "allow");
	});

	test("defers on non-MCP asks and non-MCP tools", async () => {
		const { verdict } = await start();
		assert.equal(await verdict("mcp__ci__GetPipelineHealth", "path"), "defer");
		assert.equal(await verdict("read", "tool"), "defer");
		assert.equal(await verdict("get_thing", "mcp"), "defer");
	});
});
