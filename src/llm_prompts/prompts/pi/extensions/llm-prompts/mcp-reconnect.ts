// Reconnects an MCP server that a codemode script names while none of its tools are registered,
// such as a server that was down when the session started or reloaded.
// Commands: none (runs the built-in /mcp reconnect <server>)
// Cache: reads the server names from mcp-hints-cache.json, which mcp-hints.ts writes
import fs from "node:fs";
import path from "node:path";
import { getAgentDir } from "@earendil-works/pi-coding-agent";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { cachedServers } from "../mcp-hints.ts";

const WAIT_MS = 10_000;
const POLL_MS = 100;
const RETRY_MS = 60_000;

/** The configured server names, from pi's global and project mcp.json and from extensions. */
function configuredServers(pi: ExtensionAPI, cwd: string): string[] {
	const files = [path.join(getAgentDir(), "mcp.json"), path.join(cwd, ".pi", "mcp.json")];
	const fromFiles = files.flatMap((file) => {
		try {
			return Object.keys(JSON.parse(fs.readFileSync(file, "utf8")).mcpServers ?? {});
		} catch {
			return [];
		}
	});
	return [...fromFiles, ...pi.getMcpServers().map(({ name }) => name)];
}

export default function (pi: ExtensionAPI, { waitMs = WAIT_MS }: { waitMs?: number } = {}) {
	const failedAt = new Map<string, number>();
	const registered = (server: string) => pi.getAllTools().some(({ name }) => name.startsWith(`mcp__${server.replace(/-/g, "_")}__`));
	const due = (server: string) => Date.now() - (failedAt.get(server) ?? -Infinity) > RETRY_MS;

	pi.on("tool_call", async (event, ctx) => {
		const code = event.toolName === "codemode" ? event.input.code : undefined;
		if (typeof code !== "string" || !pi.getCommands().some(({ name }) => name === "mcp")) return;
		const cached = [...cachedServers()].filter((server) => code.includes(`mcp__${server}__`) && !registered(server));
		if (cached.length === 0) return;
		// Tool names hold a server's name with "-" as "_", but /mcp reconnect needs its configured name.
		const configured = configuredServers(pi, ctx.cwd);
		const missing = cached.flatMap((server) => configured.find((name) => name.replace(/-/g, "_") === server) ?? []);
		await Promise.all(
			missing.filter(due).map(async (server) => {
				// sendUserMessage runs the command without waiting for it, so wait for the server's tools.
				pi.sendUserMessage(`/mcp reconnect ${server}`, { expandPromptTemplates: true });
				const deadline = Date.now() + waitMs;
				while (!registered(server) && Date.now() < deadline && !ctx.signal?.aborted) await new Promise((resolve) => setTimeout(resolve, POLL_MS));
				if (registered(server)) failedAt.delete(server);
				else failedAt.set(server, Date.now());
			}),
		);
		// Block the call, so the built-in MCP hook does not wait on a reconnect that is still pending.
		const down = missing.filter((server) => !registered(server));
		if (down.length > 0) return { block: true, reason: `MCP server ${down.join(", ")} did not reconnect within ${waitMs / 1000}s. Retry later.` };
	});
}
