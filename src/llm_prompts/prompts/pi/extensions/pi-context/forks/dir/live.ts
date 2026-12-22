// Picks the directory a restarted reader runs in: its own target, else the source checkout of its worktree when that was removed.
import fs from "node:fs";
import path from "node:path";
import type { Run } from "../../registry.ts";
import { expandHome } from "../../roles.ts";
import { missingHint, treeOwner } from "./removed.ts";

/** The directory `run` restarts in: `dir` while it exists, else the source checkout of the fork whose worktree it was. Throws the missing-target message where neither exists. */
export function liveDir(runs: Run[], run: Run, base: string): { dir: string; fellBack?: string; note: string } {
	const target = run.target ?? run.cwd ?? ".";
	const dir = path.resolve(base, expandHome(target));
	if (fs.existsSync(dir)) return { dir, note: "" };
	const repo = (run.tree ?? treeOwner(runs, dir)?.tree)?.repo;
	if (repo && fs.existsSync(repo)) return { dir: repo, fellBack: dir, note: `Your working directory ${dir} was removed. You run in its source checkout ${repo}.\n` };
	throw new Error(`target ${target} does not exist${missingHint(runs, dir)}`);
}
