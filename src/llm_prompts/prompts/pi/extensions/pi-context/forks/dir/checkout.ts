// Finds the git checkout a fork works in, and refuses a writer whose directory is not a checkout but holds one, such as a workspace whose packages are each a git checkout, unless a workspace provider claims it. A directory holding only linked worktrees is allowed.
import fs from "node:fs";
import path from "node:path";
import { gitOut, workspaceProvider } from "../../merge.ts";

/** How many directory levels below a writer's directory are searched for a git checkout. */
const NESTED_CHECKOUT_DEPTH = 2;

/** The git checkouts up to `depth` levels below `dir`, skipping hidden directories and `node_modules`. */
function checkoutsBelow(dir: string, depth = NESTED_CHECKOUT_DEPTH): string[] {
	if (depth === 0) return [];
	const entries = (() => {
		try {
			return fs.readdirSync(dir, { withFileTypes: true });
		} catch {
			return [];
		}
	})();
	return entries.filter((entry) => entry.isDirectory() && !entry.name.startsWith(".") && entry.name !== "node_modules").flatMap((entry) => {
		const sub = path.join(dir, entry.name);
		return fs.existsSync(path.join(sub, ".git")) ? [sub] : checkoutsBelow(sub, depth - 1);
	});
}

/** Whether the checkout at `dir` is a linked worktree: its `.git` is a file naming a gitdir under `worktrees/`. */
export function isLinkedWorktree(dir: string): boolean {
	try {
		return /^gitdir: .*[\\/]worktrees[\\/][^\\/]+\s*$/.test(fs.readFileSync(path.join(dir, ".git"), "utf8"));
	} catch {
		return false;
	}
}

/** Whether `checkout` is the worktree `fai-prompts update` keeps its conflict resolution in: `llm-prompts-resolve` directly under the repository's git common dir. */
async function isResolveWorktree(checkout: string): Promise<boolean> {
	const common = await gitOut(checkout, "rev-parse", "--path-format=absolute", "--git-common-dir").catch(() => undefined);
	return !!common && path.basename(checkout) === "llm-prompts-resolve" && path.dirname(fs.realpathSync(checkout)) === fs.realpathSync(common);
}

/** The toplevel of the git checkout at `dir`, or undefined when it is not one. For a writer whose `dir` is not a checkout, returns the one checkout below it other than a linked worktree, and throws when it holds several. With `refuse`, a writer is refused a dirty `fai-prompts update` resolve worktree, and with `fresh` as well, any dirty linked worktree, as the fresh worktree the writer gets would not hold the uncommitted work. */
export async function checkoutOf(dir: string, writes: boolean, refuse = false, fresh = false): Promise<string | undefined> {
	const checkout = await gitOut(dir, "rev-parse", "--show-toplevel").catch(() => undefined);
	if (writes && refuse && checkout && isLinkedWorktree(checkout) && (await gitOut(checkout, "status", "--porcelain").catch(() => "")).trim()) {
		if (await isResolveWorktree(checkout)) throw new Error(`${checkout} is the conflict worktree of \`fai-prompts update\`, which replays the resolution staged there: resolve the conflict and \`git add\` the files in place in this session, not through a writer, then rerun \`fai-prompts update\``);
		if (fresh) throw new Error(`${checkout} holds uncommitted changes, and a writer gets a fresh worktree that would not hold them: commit them there first, or run \`git add -N .\` and \`git diff --binary HEAD > <file>\` there, with <file> outside the checkout, and tell the writer to \`git apply <file>\` in its worktree, or use a reader to look at them`);
	}
	const below = writes && !checkout && !(await workspaceProvider()?.claims(dir)) ? checkoutsBelow(dir).filter((sub) => !isLinkedWorktree(sub)) : [];
	if (below.length === 1) return below[0];
	if (below.length) throw new Error(`${dir} is not a git checkout but holds the checkouts ${below.join(", ")}: pass one as target, so the writer gets its own worktree`);
	return checkout;
}
