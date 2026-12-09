// Registers MCP servers at a URL from the environment, since pi does not expand variables in an mcp.json url.
// Env: MCP_MEMORY_URL (registers the memory server at that URL. A memory entry in mcp.json takes precedence)
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

const URL_VARS: Record<string, string> = { memory: "MCP_MEMORY_URL" };

export default function (pi: ExtensionAPI) {
	for (const [name, variable] of Object.entries(URL_VARS)) {
		const url = process.env[variable];
		if (url) pi.registerMcpServer(name, { url });
	}
}
