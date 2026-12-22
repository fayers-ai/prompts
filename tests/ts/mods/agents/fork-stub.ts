import { execFile } from "node:child_process";
import fs from "node:fs";
import { loadMod } from "../../mod-helpers.ts";

/** Loads the fai mod with a stub `$` whose agents, notes and sent messages the test reads. */
export async function load(repo: string, files: Record<string, string> = {}, now = 0, branchTypes = '["fix=fix"]', recordTaskText = false) {
	const setNow = (value: number) => { now = value; };
	const mod = await loadMod("index.js");
	const spawned: any[] = [];
	const appended: string[] = [];
	const sent: any[] = [];
	const called: any[] = [];
	const run = (argv: string[], { cwd }: { cwd: string } = { cwd: repo }) =>
		["mkdir", "mktemp", "mv", "rm"].includes(argv[0]) || argv[2] === "echo $PPID" ? Promise.resolve({ exitCode: 0, stdout: argv[0] === "mktemp" ? "/state/mock-claim" : "123", stderr: "" }) : argv[0] === "fai-prompts" ? Promise.resolve({ exitCode: 0, stdout: argv[3] === "eta.record_task_text" ? String(recordTaskText) : branchTypes, stderr: "" }) : new Promise((resolve) => execFile(argv[0], argv.slice(1), { cwd }, (error, stdout, stderr) => resolve({ exitCode: error ? 1 : 0, stdout, stderr })));
	const $ = {
		tool: { register: async () => {}, call: async (request: any) => (called.push(request), {}) },
		command: { register: async () => {} },
		ui: { invalidate: () => {} },
		clock: { now: async () => now },
		env: { get: async (name: string) => (name === "XDG_STATE_HOME" ? "/state" : "/no/home") },
		config: { list: async () => [] },
		fs: { exists: async (file: string) => fs.existsSync(file), read: async (file: string) => { if (file in files) return files[file]; throw new Error("no file"); }, write: async (file: string, text: string) => { files[file] = text; } },
		process: { run },
		agent: { spawn: async (request: any) => (spawned.push(request), { model: "m", agentId: `agent${spawned.length}` }) },
		session: {
			id: async () => "session",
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
	const finish = (agentId: string, answer = "done", usage?: object) => Promise.all(mod.fire("turn.complete", $, { agentId, answer, usage, isAborted: false, reason: "answer" }));
	const status = async () => (await Promise.all(mod.fire("ui.render", $, { component: "StatusLine", props: { text: "" } }, async (e: any) => e)))[0].props.text as string;
	const abort = (agentId: string, reason = "cancelled") => Promise.all(mod.fire("turn.complete", $, { agentId, isAborted: true, reason }));
	const list = async (agentId?: string) => (await Promise.all(mod.fire("tool.call", $, { tool: "mcp__fai__fork_list", agentId }))).at(-1);
	return { status, setNow, plugin: mod.plugin, spawned, appended, sent, called, use, fork, resume, finish, abort, list };
}
