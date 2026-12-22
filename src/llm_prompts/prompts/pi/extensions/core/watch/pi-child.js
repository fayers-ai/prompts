// Runs a tool watcher as a `pi -p` child that exposes only its MCP tools, as the runner a pi extension hands the shared tool watcher code.
import { spawn } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { childReplyReader, maxCallCost, toolWatcherPrompt } from "../watcher/index.js";

const CHILD_TIMEOUT_MS = 120_000;
export const MAX_CHILD_TURNS = 10;
const STDERR_TAIL_CHARS = 300;
/** @type {Set<import("node:child_process").ChildProcess>} */
const children = new Set();

/**
 * The `pi -p` arguments of a tool watcher's child: no session, discovered resources or context files, trusted project-local files, only the watcher's tools, and the MCP extension then each of `extensions`.
 * @param {import("../watcher/index.js").Watcher} watcher
 * @param {string} model `<provider>/<id>`
 * @param {string[]} extensions extension paths the child loads after the MCP extension, such as a provider
 * @param {string} message
 */
export const toolWatcherArgs = (watcher, model, extensions, message) => [
	"-p",
	"--no-session",
	"-ne",
	"-ns",
	"-np",
	"-nc",
	"--approve",
	"--mode",
	"json",
	"--model",
	model,
	"--tools",
	watcher.tools.join(","),
	"--system-prompt",
	toolWatcherPrompt(watcher),
	"-e",
	"builtin:mcp",
	...extensions.flatMap((extension) => ["-e", extension]),
	message,
];

/**
 * The MCP servers a tool watcher's tools name (`mcp__<server>__<tool>`), each with direct exposure, and each other user-level server turned off, as a `.pi/mcp.json` object.
 * @param {import("../watcher/index.js").Watcher} watcher
 * @param {string[]} userServers the server names of the user's `mcp.json`
 */
export const toolWatcherMcp = ({ tools }, userServers = []) => {
	const named = new Set(tools.flatMap((tool) => /^mcp__(.+?)__/.exec(tool)?.slice(1) ?? []));
	const off = userServers.filter((server) => !named.has(server)).map((server) => [server, { enabled: false }]);
	return { mcpServers: Object.fromEntries([...off, ...[...named].map((server) => [server, { exposure: "direct" }])]) };
};

/**
 * The server names of the user's `<agentDir>/mcp.json`, or none when it cannot be read.
 * @param {string} agentDir
 */
const userServers = (agentDir) => {
	try {
		return Object.keys(JSON.parse(fs.readFileSync(path.join(agentDir, "mcp.json"), "utf8")).mcpServers ?? {});
	} catch {
		return [];
	}
};

/** Stops each running tool watcher child. */
export function toolWatcherKill() {
	for (const child of children) child.kill();
}

/**
 * The runner of tool watcher children for `run`: each call runs the watcher as a `pi -p` child in `<agentDir>/pi-context/tool-watcher/<name>`, whose `.pi/mcp.json` exposes the MCP servers of its tools directly and turns off the user's other servers, and returns the child's usage, reply text and any failure. It stops a child that runs over CHILD_TIMEOUT_MS, MAX_CHILD_TURNS turns or `maxCost` when that is above zero, and then charges the most cost of a message in flight at the `rates`. PI_WATCHER_PI overrides the pi command.
 * @param {{ agentDir: string, extensions: string[] }} run
 */
export const piChildRunner = ({ agentDir, extensions }) =>
	/** @param {{ watcher: import("../watcher/index.js").Watcher, model: string, message: string, maxCost: number, rates?: { input?: number, output?: number } }} call */
	async ({ watcher, model, message, maxCost, rates }) => {
		const dir = path.join(agentDir, "pi-context", "tool-watcher", watcher.name);
		fs.mkdirSync(path.join(dir, ".pi"), { recursive: true });
		fs.writeFileSync(path.join(dir, ".pi", "mcp.json"), JSON.stringify(toolWatcherMcp(watcher, userServers(agentDir))));
		const args = toolWatcherArgs(watcher, model, extensions, message);
		const [command, ...prefix] = process.env.PI_WATCHER_PI ? [process.env.PI_WATCHER_PI] : [process.execPath, process.argv[1] ?? ""];
		const child = spawn(command ?? "pi", [...prefix, ...args], { cwd: dir, stdio: ["ignore", "pipe", "pipe"] });
		children.add(child);
		const reader = childReplyReader();
		let [stderr, stopped] = ["", ""];
		const stop = (/** @type {string} */ why) => {
			stopped ||= why;
			child.kill();
		};
		const timer = setTimeout(() => stop(`it ran over ${CHILD_TIMEOUT_MS / 1000} s`), CHILD_TIMEOUT_MS);
		child.stdout.setEncoding("utf8").on("data", (chunk) => {
			const { usage, turns } = reader.push(chunk);
			if (turns > MAX_CHILD_TURNS) stop(`it ran over ${MAX_CHILD_TURNS} turns`);
			else if (maxCost > 0 && usage.cost.total > maxCost) stop("it ran over its budget");
		});
		child.stderr.setEncoding("utf8").on("data", (chunk) => {
			stderr = (stderr + chunk).slice(-STDERR_TAIL_CHARS);
		});
		/** @type {string | undefined} */
		const failure = await new Promise((resolve) => {
			child.on("error", (/** @type {NodeJS.ErrnoException} */ error) => resolve(error.code ?? error.message));
			child.on("close", (code, signal) => resolve(stopped || (code ? `exit code ${code}` : signal ? `signal ${signal}` : undefined)));
		});
		clearTimeout(timer);
		children.delete(child);
		const reply = reader.end();
		if (failure && reply.inFlight) reply.usage.cost.total += maxCallCost(rates, [toolWatcherPrompt(watcher), message]);
		return { ...reply, failure: failure && [failure, stderr.trim()].filter(Boolean).join(": ") };
	};
