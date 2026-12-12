// Tells whether a fork still works in a kept worktree, so a new fork may take the worktree over.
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

/** Whether a live fork of this session has `dir` as its worktree, or any process of any session has its working directory in `dir` (read from /proc, where the platform has it). */
export function inUse(dir: string): boolean {
	const tree = real(dir);
	if (forkRegistry()?.all().some((run) => isLive(run) && run.tree && within(tree, real(run.tree.path)))) return true;
	let pids: string[] = [];
	try {
		pids = fs.readdirSync("/proc").filter((name) => /^\d+$/.test(name));
	} catch {
		return false;
	}
	return pids.some((pid) => {
		try {
			return within(tree, fs.readlinkSync(`/proc/${pid}/cwd`));
		} catch {
			return false;
		}
	});
}
