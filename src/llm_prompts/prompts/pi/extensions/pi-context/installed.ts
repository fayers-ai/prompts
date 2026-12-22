import { execFileSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { getAgentDir } from "@earendil-works/pi-coding-agent";

const projectPaths = new Map<string, string>();

/** `target` with its linked git worktree swapped for the primary checkout, so a worktree path matches its repo's projects key. A path outside git, in a primary checkout or in a submodule stays as it is. Cached per directory. */
export function projectPath(target: string): string {
	let dir = path.resolve(target);
	while (!fs.existsSync(dir) || !fs.statSync(dir).isDirectory()) dir = path.dirname(dir);
	let root = projectPaths.get(dir);
	if (root === undefined) {
		root = dir;
		try {
			const [top, gitDir, common] = execFileSync("git", ["rev-parse", "--path-format=absolute", "--show-toplevel", "--absolute-git-dir", "--git-common-dir"], { cwd: dir, encoding: "utf8", stdio: ["ignore", "pipe", "ignore"] }).trim().split("\n");
			if (gitDir !== common) root = path.join(path.dirname(common), path.relative(top, dir));
		} catch {}
		projectPaths.set(dir, root);
	}
	return path.join(root, path.relative(dir, path.resolve(target)));
}

/** The JSON object in `file`, or `{}` when it is missing or invalid. */
export function readJson(file: string): Record<string, unknown> {
	try { return JSON.parse(fs.readFileSync(file, "utf8")) as Record<string, unknown>; } catch { return {}; }
}

/** One value of the installed `pi-context/forks.json`, or undefined when the file or key is missing. With `target`, the value under the longest key of its `projects` map that holds `projectPath(target)` and sets `key` comes first. */
export function installedValue(key: string, agentDir = getAgentDir(), target?: string): unknown {
	let forks: { projects?: Record<string, Record<string, unknown>> } & Record<string, unknown>;
	try {
		forks = JSON.parse(fs.readFileSync(path.join(agentDir, "pi-context", "forks.json"), "utf8")) ?? {};
	} catch {
		return undefined;
	}
	const at = target && projectPath(target);
	const [, values] = (at && Object.entries(forks.projects ?? {}).filter(([dir, values]) => key in values && inside(at, dir)).sort(([a], [b]) => b.length - a.length)[0]) || [];
	return values ? values[key] : forks[key];
}

/** `target` with its symlinks resolved, or only made absolute when it does not exist. */
function realPath(target: string): string {
	try {
		return fs.realpathSync(target);
	} catch {
		return path.resolve(target);
	}
}

/** Whether `cwd` is `dir` or inside it, with a leading `~` in `dir` expanded and symlinks on both sides resolved. */
export function inside(cwd: string, dir: string): boolean {
	return !path.relative(realPath(dir.replace(/^~(?=$|\/)/, os.homedir())), realPath(cwd)).startsWith("..");
}

/** Whether maintenance mode is on in `cwd`: `maintenance` of the installed `forks.json` is true, and `cwd` is its `maintenanceDir` or inside it when one is set. */
export function maintenanceOn(cwd: string, agentDir = getAgentDir()): boolean {
	const dir = installedValue("maintenanceDir", agentDir);
	return installedValue("maintenance", agentDir) === true && (typeof dir !== "string" || inside(cwd, dir));
}

/** One value of the installed `forks.json`, or `fallback` when it is missing or not of the same type. */
export function installedOr<T>(key: string, fallback: T): T {
	const value = installedValue(key);
	return typeof value === typeof fallback ? (value as T) : fallback;
}

const defaultsFile = path.join(path.dirname(fileURLToPath(import.meta.url)), "settings-defaults.json");
if (!fs.existsSync(defaultsFile)) throw new Error(`pi-context: ${defaultsFile} is missing, so reinstall`);
const defaults = readJson(defaultsFile) as { ceilingTokens: number; nudgeTokens: number; paceMinutes: number[]; foldShape: string; warmForkMaxTokens: number; resumeRewindTokens: number; trimStepTokens: number; maxLoadPerCore: number; afkTargetForks: number; cacheMissTokens: number; maxLive: number; maxReaders: number; maxWork: number; maxDiscovered: number; afkMaxWork: number; maxPendingAsks: number; afkMaxPendingAsks: number; collapseTurns: boolean; shellDirs: string[]; pinUserApproval: boolean; requireTier: boolean; ownBase: string; workspaceMarker: string; workspaceCreate: string; workspaceRemove: string };

/** One `config.toml` setting from the installed `forks.json`, else its default from `settings-defaults.json`, which is generated from the settings table. */
export function installedSetting<K extends keyof typeof defaults>(key: K): (typeof defaults)[K] {
	return installedOr<(typeof defaults)[K]>(key, defaults[key]);
}

/** The generated default of a `config.toml` setting, ignoring the installed `forks.json`. */
export function settingDefault<K extends keyof typeof defaults>(key: K): (typeof defaults)[K] {
	return defaults[key];
}
