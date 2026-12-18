// Keeps a `cd` made in the bash tool for the next calls, so relative paths in later tool calls follow it.
// Config: `shell_dirs` under `[tuning]` in config.toml, installed as `shellDirs` in pi-context/forks.json.
import { AsyncLocalStorage } from "node:async_hooks";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import {
	createBashToolDefinition, createEditToolDefinition, createFindToolDefinition, createGrepToolDefinition,
	createLsToolDefinition, createReadToolDefinition, createWriteToolDefinition,
} from "@earendil-works/pi-coding-agent";
import type { ExtensionAPI, ToolDefinition } from "@earendil-works/pi-coding-agent";
import { installedSetting } from "../../pi-context/installed.ts";

const CUSTOM_TYPE = "bash-cwd";
const GUIDELINE = "A cd in bash stays in effect for later calls inside the session directory, and relative paths follow it.";
/** Key of a global function that returns the directory the bash tool is in, for guards that check the repo of a shell command. */
export const SHELL_CWD_KEY = Symbol.for("llm-prompts.shell-cwd");

const quote = (value: string): string => `'${value.replaceAll("'", "'\\''")}'`;
const within = (dir: string, parent: string): boolean => !path.relative(parent, dir).startsWith("..");
const isDir = (dir: string): boolean => fs.statSync(dir, { throwIfNoEntry: false })?.isDirectory() ?? false;
const real = (dir: string): string | undefined => { try { return fs.realpathSync(dir); } catch { return undefined; } };
const tilde = (dir: string): string => dir.replace(/^~(?=$|\/)/, os.homedir());

export default function (pi: ExtensionAPI) {
	let home = process.cwd();
	let allowed = [home];
	let tracked = home;
	let started = 0;
	const calls = new AsyncLocalStorage<{ file: string }>();
	(globalThis as Record<symbol, unknown>)[SHELL_CWD_KEY] = () => tracked;
	const withShellCwd = <T extends { execute: (...args: never[]) => unknown }>(def: T): T => ({
		...def,
		execute: (id: unknown, params: unknown, signal: unknown, onUpdate: unknown, ctx: unknown) =>
			(def.execute as (...args: unknown[]) => unknown)(id, params, signal, onUpdate, Object.create(ctx as object, { cwd: { value: tracked } })),
	});
	const inBounds = (dir: string): boolean => allowed.some((parent) => within(dir, parent));
	// Moves the tracked directory to `dir`, or back home where `dir` is outside the allowed ones. Returns the note for the model, if any.
	function track(dir: string): string | undefined {
		if (!dir || dir === tracked) return undefined;
		if (!inBounds(dir)) {
			tracked = home;
			return `[cwd: ${home}] cd left the allowed directories, so the shell is back in ${home}. Use change_dir to move the session.`;
		}
		tracked = dir;
		pi.appendEntry(CUSTOM_TYPE, { cwd: dir });
		return `[cwd: ${dir}]`;
	}
	const bash = createBashToolDefinition(home, {
		spawnHook: (spawn) => {
			const call = calls.getStore();
			return call ? { ...spawn, command: `trap 'pwd -P >| ${quote(call.file)}' EXIT; ${spawn.command}` } : spawn;
		},
	});
	const shell = withShellCwd(bash);
	pi.on("session_start", (_event, ctx) => {
		home = tracked = real(ctx.cwd) ?? ctx.cwd;
		allowed = [home, ...installedSetting("shellDirs").map((dir) => real(tilde(dir))).filter((dir): dir is string => !!dir)];
		const saved = ctx.sessionManager.getBranch().filter((entry) => entry.type === "custom" && entry.customType === CUSTOM_TYPE).at(-1) as { data?: { cwd?: string } } | undefined;
		const dir = saved?.data?.cwd;
		if (dir && isDir(dir) && inBounds(dir)) tracked = dir;
	});
	pi.on("tool_call", (event) => {
		const input = event.input as { action?: string; cwd?: string };
		if (event.toolName === "process" && input.action === "start") input.cwd ??= tracked;
	});
	for (const create of [createReadToolDefinition, createEditToolDefinition, createWriteToolDefinition, createGrepToolDefinition, createFindToolDefinition, createLsToolDefinition]) {
		pi.registerTool(withShellCwd(create(home)) as ToolDefinition);
	}
	pi.registerTool({
		...shell,
		promptGuidelines: [...(shell.promptGuidelines ?? []), GUIDELINE],
		async execute(id, params, signal, onUpdate, ctx) {
			const file = path.join(os.tmpdir(), `bash-cwd-${process.pid}-${started++}`);
			fs.writeFileSync(file, "", { flag: "wx", mode: 0o600 });
			try {
				const result = await calls.run({ file }, () => shell.execute(id, params, signal, onUpdate, ctx));
				const note = track(fs.readFileSync(file, "utf8").trim());
				return note ? { ...result, content: [...result.content, { type: "text" as const, text: `\n${note}` }] } : result;
			} finally {
				fs.rmSync(file, { force: true });
			}
		},
	});
}
