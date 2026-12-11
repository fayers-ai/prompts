// Finds the main checkout of a linked git worktree.
import fs from "node:fs";
import path from "node:path";

/** The main checkout of the linked git worktree `dir`, or undefined where `dir` is not one. */
export function mainCheckout(dir: string): string | undefined {
	try {
		const gitdir = path.resolve(dir, /^gitdir: (.+)$/m.exec(fs.readFileSync(path.join(dir, ".git"), "utf8"))?.[1] ?? "");
		return path.dirname(path.resolve(gitdir, fs.readFileSync(path.join(gitdir, "commondir"), "utf8").trim()));
	} catch {
		return undefined;
	}
}
