// The worktree a finished writer continues in when fork_resume gives it a task: its kept one, or a move onto another branch.
import { moveWorktree, resumeWorktree, type Worktree } from "../merge.ts";

/** Continues `tree` in place when `branch` is unset or is the branch it already holds, else moves it onto `branch`. */
export async function continueTree(tree: Worktree, root: string, name: string, branch?: string): Promise<Worktree> {
	return branch && branch !== tree.branch ? moveWorktree(tree, root, name, branch) : resumeWorktree(tree, root, name);
}
