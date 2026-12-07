import { longFilesNote } from "../long-files.ts";
import { packagesNote } from "../packages.ts";

/** Names the git checkout when it sits inside a worktree root that is not one, then the package and file-length notes for that checkout. */
export function checkoutNotes(tree: { path: string; checkout?: string }, task: string): string {
	const dir = tree.checkout ?? tree.path;
	return `${dir !== tree.path ? `Your git checkout: ${dir}. Run git commands there.\n` : ""}${packagesNote(dir)}${longFilesNote(dir, task)}`;
}
