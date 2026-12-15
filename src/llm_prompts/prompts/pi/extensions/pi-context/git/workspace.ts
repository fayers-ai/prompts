// Makes a writer's worktree in a multi-package workspace root (not a git checkout) by running shell commands from settings.
// Config: forks.workspace_marker, forks.workspace_create and forks.workspace_remove in config.toml (a file name that marks a multi-package workspace root, and the shell commands, with {root}, {path} and {name} placeholders, that make and remove a writer's worktree of it at <root>/worktrees/fork-<name>). The provider registers when no other extension registered one, and claims nothing until workspace_marker and workspace_create are set.
import { spawn } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { installedSetting } from "../installed.ts";
import { WORKSPACE_PROVIDER, type WorkspaceProvider } from "../merge.ts";

/** The longest a workspace command may run before it is killed. */
const COMMAND_TIMEOUT_MS = 10 * 60_000;
const quote = (text: string) => `'${text.replaceAll("'", "'\\''")}'`;

/** Runs the command `template` in `cwd` with each `{key}` of `values` replaced by its shell-quoted value, and rejects with its stderr when it exits non-zero. */
function run(template: string, cwd: string, values: Record<string, string>): Promise<void> {
	const command = template.replace(/\{(\w+)\}/g, (match, key: string) => (key in values ? quote(values[key]) : match));
	return new Promise((resolve, reject) => {
		const child = spawn("sh", ["-c", command], { cwd, stdio: ["ignore", "ignore", "pipe"], timeout: COMMAND_TIMEOUT_MS });
		let err = "";
		child.stderr.on("data", (chunk) => (err += chunk));
		child.on("error", reject);
		child.on("close", (code, signal) => (code === 0 ? resolve() : reject(new Error(`workspace command failed (${signal ? `${signal} after ${COMMAND_TIMEOUT_MS / 60_000} minutes at most` : `exit ${code}`}): ${err.trim()}`))));
	});
}

/** The workspace provider the `forks.workspace_*` settings configure. */
export const settingsProvider: WorkspaceProvider = {
	async claims(dir) {
		const marker = installedSetting("workspaceMarker");
		return Boolean(marker && installedSetting("workspaceCreate") && fs.existsSync(path.join(dir, marker)));
	},
	async create(dir, name) {
		const made = path.join(dir, "worktrees", `fork-${name}`);
		await run(installedSetting("workspaceCreate"), dir, { root: dir, path: made, name });
		if (!fs.existsSync(made)) throw new Error(`workspace command did not make ${made}`);
		return { path: made };
	},
	async remove(made) {
		const remove = installedSetting("workspaceRemove");
		if (remove) await run(remove, path.dirname(path.dirname(made)), { root: path.dirname(path.dirname(made)), path: made });
	},
};

/** Registers `settingsProvider` on `globalThis[WORKSPACE_PROVIDER]` when no provider is registered yet, and its `claims` stays false until the marker and create settings are set. */
export function registerWorkspaceProvider(): void {
	const registry = globalThis as { [WORKSPACE_PROVIDER]?: WorkspaceProvider };
	if (!registry[WORKSPACE_PROVIDER]) registry[WORKSPACE_PROVIDER] = settingsProvider;
}
