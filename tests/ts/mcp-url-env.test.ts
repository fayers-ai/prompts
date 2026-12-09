import assert from "node:assert/strict";
import { test } from "node:test";
import { loadExtension } from "./helpers.ts";

const registered = async (url?: string) => {
	const servers: [string, unknown][] = [];
	if (url) process.env.MCP_MEMORY_URL = url;
	else delete process.env.MCP_MEMORY_URL;
	try {
		await loadExtension("mcp-url-env/index", { pi: { registerMcpServer: (name: string, config: unknown) => servers.push([name, config]) } as any });
	} finally {
		delete process.env.MCP_MEMORY_URL;
	}
	return servers;
};

test("registers the memory server at MCP_MEMORY_URL", async () => {
	assert.deepEqual(await registered("http://localhost:4123/mcp"), [["memory", { url: "http://localhost:4123/mcp" }]]);
});

test("registers nothing without MCP_MEMORY_URL", async () => {
	assert.deepEqual(await registered(), []);
});
