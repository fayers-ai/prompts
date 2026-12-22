// Decides when a writer works in place in a linked git worktree it was given as `target`, and refuses a second live writer there.
import type { Run } from "../../registry.ts";
import { isLive } from "../../registry.ts";
import { isLinkedWorktree } from "./checkout.ts";

/** The checkout a writer works in place in: `checkout` when `target` names a linked worktree and no `branch` or `base` asks for a branch of its own, else undefined. */
export function inPlaceCheckout(checkout: string | undefined, params: { target?: string; branch?: string; base?: string }): string | undefined {
	return checkout && params.target !== undefined && params.branch === undefined && params.base === undefined && isLinkedWorktree(checkout) ? checkout : undefined;
}

/** Throws when a live writer other than `name` already writes in place in `checkout`. */
export function assertNoLiveWriter(runs: Run[], checkout: string, name: string): void {
	const other = runs.find((run) => run.name !== name && isLive(run) && run.role !== "reader" && run.worktree === checkout && !run.tree);
	if (other) throw new Error(`fork ${other.name} already writes in place in ${checkout}: wait for it to finish, or give the new writer its own worktree with branch`);
}

/** Tells a writer with no worktree of its own that it writes in place in `dir`, and what that means for its commits. */
export const inPlaceNote = (dir: string): string =>
	isLinkedWorktree(dir)
		? `${dir} is a linked git worktree, so you have no worktree of your own: write in place there. Nothing lands. Commit on its branch. Do not remove the worktree or its branch.\n`
		: `${dir} is not a git checkout, so you have no worktree: write in place there. Nothing lands.\n`;
