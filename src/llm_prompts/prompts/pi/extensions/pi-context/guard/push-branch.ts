// Blocks a writer's `git push` whose destination branch is not the branch its worktree has checked out.
import fs from "node:fs";
import path from "node:path";
import { QUOTED } from "./inline.ts";

/** The branch checked out in the git worktree `dir`, or undefined where it is detached or `dir` is no worktree. */
function currentBranch(dir: string): string | undefined {
	try {
		const dotGit = path.join(dir, ".git");
		const gitdir = fs.statSync(dotGit).isDirectory() ? dotGit : path.resolve(dir, /^gitdir: (.+)$/m.exec(fs.readFileSync(dotGit, "utf8"))?.[1] ?? "");
		return /^ref: refs\/heads\/(.+)$/m.exec(fs.readFileSync(path.join(gitdir, "HEAD"), "utf8"))?.[1];
	} catch {
		return undefined;
	}
}

const PUSH = /(?:^|[;&|\n(]\s*)(?:\w+=\S*\s+)*git(?:\s+(?:-[cC]\s+\S+|-\S+))*\s+push\b([^;&|\n)]*)/g;
const VALUE_FLAGS = new Set(["--repo", "-o", "--push-option", "--receive-pack", "--exec", "--force-with-lease-ref"]);

/** The refspec destinations of one `git push` argument list. Bare `HEAD` and tag or other non-branch refs are not judged. */
function destinations(args: string): string[] {
	const words = args.trim().split(/\s+/).filter(Boolean).map((word) => word.replace(/^(['"])(.*)\1$/, "$2"));
	const positional: string[] = [];
	for (let i = 0; i < words.length; i++) {
		const redirect = /^\d*(?:&?>>?|<)(.*)$/.exec(words[i]);
		if (redirect) {
			if (!redirect[1]) i++;
		} else if (VALUE_FLAGS.has(words[i])) i++;
		else if (!words[i].startsWith("-")) positional.push(words[i]);
	}
	return positional.slice(1).map((spec) => spec.replace(/^\+/, "")).map((spec) => spec.slice(spec.indexOf(":") + 1)).map((dest) => dest.replace(/^refs\/heads\//, "")).filter((dest) => dest !== "HEAD" && !dest.startsWith("refs/") && dest !== "");
}

/** The block reason for a push in `command` that targets a branch other than the one checked out in `worktree`. */
export function pushBranchBlock(command: string, worktree: string): string | undefined {
	const branch = currentBranch(worktree);
	if (!branch) return undefined;
	for (const [, args] of command.replace(QUOTED, "''").matchAll(PUSH)) {
		const other = destinations(args).find((dest) => dest !== branch);
		if (other) return `role writer may push only the branch its worktree has checked out, but this push targets ${other}. Remedy: push to the current branch ${branch}, for example git push origin HEAD. To push ${other}, reply blocked so your lead can run fork_resume({name, task, branch: "${other}"})`;
	}
	return undefined;
}
