// Tells whether a fork still works in a kept worktree, so a new fork may take the worktree over.
import { spawnSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { forkRegistry, isLive } from "../../registry.ts";

const within = (dir: string, child: string) => !path.relative(dir, child).startsWith("..");

const real = (file: string): string => {
	try {
		return fs.realpathSync(file);
	} catch {
		return path.resolve(file);
	}
};

/** The working directory of every process, from `procDir` where the platform has it, else from lsof (macOS has no /proc), or undefined when neither lists them. */
function processDirs(procDir: string): string[] | undefined {
	try {
		return fs.readdirSync(procDir).filter((name) => /^\d+$/.test(name)).flatMap((pid) => {
			try {
				return [fs.readlinkSync(`${procDir}/${pid}/cwd`)];
			} catch {
				return [];
			}
		});
	} catch {
		// no /proc: ask lsof
	}
	const listed = spawnSync("lsof", ["-d", "cwd", "-Fn"], { encoding: "utf8", timeout: 10_000, maxBuffer: 64 * 1024 * 1024 });
	const dirs = (listed.stdout ?? "").split("\n").filter((line) => line.startsWith("n/")).map((line) => line.slice(1));
	return listed.status && !dirs.length ? undefined : dirs;
}

/** Whether a live fork of this session has `dir` as its worktree, or any process of any session has its working directory in `dir` (read from /proc, else from lsof). */
export function inUse(dir: string, procDir = "/proc"): boolean {
	const tree = real(dir);
	if (forkRegistry()?.all().some((run) => isLive(run) && run.tree && within(tree, real(run.tree.path)))) return true;
	return processDirs(procDir)?.some((cwd) => within(tree, cwd)) ?? false;
}

/** The name of the fork whose worktree is `dir`, if a fork of this session has it. */
export function ownerOf(dir: string): string | undefined {
	return forkRegistry()?.all().find((run) => run.tree && real(run.tree.path) === real(dir))?.name;
}
