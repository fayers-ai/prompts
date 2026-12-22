// Explains a missing fork target: the removed worktree of a landed writer, else the sibling directories that look like it.
import path from "node:path";
import type { Run } from "../../registry.ts";
import { similarDirs } from "./similar.ts";

/** The fork whose worktree `dir` was. */
export function treeOwner(runs: Run[], dir: string): Run | undefined {
	return runs.find((candidate) => [candidate.tree?.path, candidate.worktree].some((tree) => tree !== undefined && path.resolve(tree) === dir));
}

/** The hint after "target <path> does not exist": names the fork whose worktree `dir` was and its source checkout, else the similar sibling directories. */
export function missingHint(runs: Run[], dir: string): string {
	const run = treeOwner(runs, dir);
	if (!run) return similarDirs(dir);
	const repo = run.tree?.repo;
	const branch = run.tree?.branch ?? run.branch;
	return `. It was the worktree of fork ${run.name}, removed once its work landed${repo ? `. Use its source checkout ${repo}${branch ? ` on ${branch}` : ""}` : ""}`;
}
