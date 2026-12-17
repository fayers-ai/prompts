import assert from "node:assert/strict";
import { writeFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "vitest";
import { fauxAssistantMessage, fauxProvider, fauxToolCall } from "@earendil-works/pi-ai";
import { createAgentSession, createCodemodeExtension, createMcpExtension, DefaultResourceLoader, ModelRuntime, SessionManager, SettingsManager } from "@earendil-works/pi-coding-agent";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import mcpReconnect from "../../../src/llm_prompts/prompts/pi/extensions/llm-prompts/mcp-reconnect.ts";
import { eventually, tempDir } from "../helpers.ts";

type Message = { id?: number; method?: string };

/** An in-memory MCP server with one `ping` tool, which refuses connections while `state` is "down" and never answers while it is "hangs". */
function fakeServer() {
	const server = { state: "down" as "down" | "up" | "hangs", attempts: 0 };
	const createTransport = () => {
		const listeners = new Set<(message: unknown) => void>();
		const answers: Record<string, unknown> = {
			initialize: { protocolVersion: "2025-06-18", capabilities: { tools: {} }, serverInfo: { name: "mem", version: "1" } },
			"tools/list": { tools: [{ name: "ping", description: "Answers pong.", inputSchema: { type: "object" } }] },
			"tools/call": { content: [{ type: "text", text: "pong" }] },
		};
		return {
			async start() {
				server.attempts++;
				if (server.state === "down") throw new Error("connection refused");
				if (server.state === "hangs") await new Promise(() => {});
			},
			async send({ id, method }: Message) {
				if (id !== undefined && method) queueMicrotask(() => listeners.forEach((listener) => listener({ jsonrpc: "2.0", id, result: answers[method] ?? {} })));
			},
			async close() {},
			onMessage: (listener: (message: unknown) => void) => (listeners.add(listener), () => listeners.delete(listener)),
			onError: () => () => {},
			onClose: () => () => {},
		};
	};
	return { server, createTransport };
}

/** A session whose `my-mem` server refuses connections at startup, then `state` says how it answers. */
async function startSession(state: "up" | "hangs") {
	const dir = tempDir("mcp-reconnect");
	process.env.PI_CODING_AGENT_DIR = dir;
	writeFileSync(join(dir, "mcp.json"), JSON.stringify({ mcpServers: { "my-mem": { command: "fake" } } }));
	writeFileSync(join(dir, "mcp-hints-cache.json"), JSON.stringify({ mcp__my_mem__ping: { name: "mcp__my_mem__ping", description: "Answers pong." } }));
	const { server, createTransport } = fakeServer();
	const mcp = createMcpExtension({
		loadConfig: () => ({ servers: [{ name: "my-mem", config: { command: "fake", timeout: 600 }, source: "test" }], errors: [] }),
		createTransport: createTransport as never,
		logPath: join(dir, "mcp.log"),
	});
	const faux = fauxProvider();
	const modelRuntime = await ModelRuntime.create({ authPath: join(dir, "auth.json"), modelsPath: null, refreshOnCreate: false });
	modelRuntime.registerNativeProvider(faux.provider);
	// pi loads its built-in extensions after the ones on disk, so their hooks run last.
	const extensionFactories = [(pi: ExtensionAPI) => mcpReconnect(pi, { waitMs: 200 }), createCodemodeExtension(), mcp];
	const resourceLoader = new DefaultResourceLoader({ cwd: dir, agentDir: dir, noExtensions: true, noSkills: true, noPromptTemplates: true, noThemes: true, noContextFiles: true, extensionFactories });
	await resourceLoader.reload();
	const { session } = await createAgentSession({ cwd: dir, agentDir: dir, model: faux.getModel(), modelRuntime, resourceLoader, sessionManager: SessionManager.inMemory(dir), settingsManager: SettingsManager.inMemory({}) });
	await session.bindExtensions({});
	await eventually(() => server.attempts > 0);
	server.state = state;
	faux.setResponses([fauxAssistantMessage([fauxToolCall("codemode", { code: "return (await tools.mcp__my_mem__ping({})).content[0].text" })]), fauxAssistantMessage("done")]);
	await session.prompt("go");
	const result: any = session.messages.find((message: any) => message.role === "toolResult");
	session.dispose();
	delete process.env.PI_CODING_AGENT_DIR;
	return result.content.map((part: any) => part.text).join("");
}

test("a script naming a server that was down at startup reconnects it and calls its tool", async () => {
	assert.match(await startSession("up"), /pong/);
});

test("a script naming a server whose reconnect hangs is blocked once the wait ends", { timeout: 20_000 }, async () => {
	assert.match(await startSession("hangs"), /my-mem.*did not reconnect/);
});
