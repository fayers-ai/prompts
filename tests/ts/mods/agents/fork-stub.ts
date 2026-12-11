import { execFile } from "node:child_process";
import fs from "node:fs";
import { loadMod } from "../../mod-helpers.ts";

/** Loads the fai mod with a stub `$` whose agents, notes and sent messages the test reads. */
export async function load(repo: string) {
	const mod = await loadMod("index.js");
	const spawned: any[] = [];
	const appended: string[] = [];
	const sent: any[] = [];
	const called: any[] = [];
	const run = (argv: string[], { cwd }: { cwd: string }) =>
		new Promise((resolve) => execFile(argv[0], argv.slice(1), { cwd }, (error, stdout, stderr) => resolve({ exitCode: error ? 1 : 0, stdout, stderr })));
	const $ = {
		tool: { register: async () => {}, call: async (request: any) => (called.push(request), {}) },
		command: { register: async () => {} },
		ui: { invalidate: () => {} },
		clock: { now: async () => 0 },
		env: { get: async () => "/no/home" },
		config: { list: async () => [] },
		fs: { exists: async (file: string) => fs.existsSync(file), read: async () => { throw new Error("no file"); } },
		process: { run },
		agent: { spawn: async (request: any) => (spawned.push(request), { model: "m", agentId: `agent${spawned.length}` }) },
		session: {
			root: async () => repo,
			usage: async () => ({ context: {}, promptCache: null }),
			append: async ({ message }: any) => {
				if (!message.content.every((block: any) => block?.type === "text" && typeof block.text === "string")) throw new Error("$.session.append takes content as an array of text blocks");
				appended.push(message.content.map((block: any) => block.text).join(""));
			},
			send: async (request: any) => (sent.push(request), { isDelivered: true }),
		},
	};
	await Promise.all(mod.fire("session.start", $, {}));
	const use = async (event: object) => (await Promise.all(mod.fire("tool.call", $, event, async () => ({ result: "unhandled" }))))[0];
	const call = (tool: string, input: object) => use({ tool: `mcp__fai__${tool}`, ...input });
	const fork = (input: object) => call("fork", input);
	const resume = (input: object) => call("fork_resume", input);
	const finish = (agentId: string, answer = "done") => Promise.all(mod.fire("turn.complete", $, { agentId, answer, isAborted: false, reason: "answer" }));
	const abort = (agentId: string, reason = "cancelled") => Promise.all(mod.fire("turn.complete", $, { agentId, isAborted: true, reason }));
	const list = async (agentId?: string) => (await Promise.all(mod.fire("tool.call", $, { tool: "mcp__fai__fork_list", agentId }))).at(-1);
	return { plugin: mod.plugin, spawned, appended, sent, called, use, fork, resume, finish, abort, list };
}
