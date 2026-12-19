// Lists the paths that git worktree add, git clone, git -C, mkdir, touch and sed -i write, so the writer guard can check them.
import path from "node:path";
import { copyTarget, homeWord, type Token } from "../shell-writes.ts";

const GIT_WRITES = new Set(["add", "am", "apply", "checkout", "cherry-pick", "clean", "clone", "commit", "fetch", "init", "merge", "mv", "pull", "rebase", "reset", "restore", "revert", "rm", "submodule", "switch", "tag", "worktree"]);
const GIT_OPTIONS_WITH_VALUE = new Set(["-c", "--git-dir", "--work-tree", "--namespace"]);
const CLONE_OPTIONS_WITH_VALUE = new Set(["-b", "--branch", "-o", "--origin", "--depth", "-c", "--config", "--reference", "--separate-git-dir", "-j", "--jobs"]);

const operands = (args: Token[]) => args.filter(({ word }) => !word.startsWith("-"));

/** The operands of `args` that are not flags or the value of one of the flags in `withValue`. */
function positional(args: Token[], withValue: Set<string>): Token[] {
	return args.filter(({ word }, i) => !word.startsWith("-") && !withValue.has(args[i - 1]?.word ?? ""));
}

/** The paths `git <args>` writes, as tokens relative to `dir`. Its `-C` directory counts when the subcommand changes the repo. */
function gitWrites(args: Token[], dir: string, resolve: (token: Token | undefined, base?: string) => string[]): string[] {
	let base = dir;
	let i = 0;
	while (i < args.length && args[i].word.startsWith("-")) {
		const isC = args[i].word === "-C";
		if (isC) base = resolve(args[i + 1], base)[0] ?? base;
		i += isC || GIT_OPTIONS_WITH_VALUE.has(args[i].word) ? 2 : 1;
	}
	const sub = args[i]?.word;
	const rest = args.slice(i + 1);
	if (!sub || !GIT_WRITES.has(sub)) return [];
	const writes = base === dir ? [] : [base];
	if (sub === "worktree" && rest[0]?.word === "add") writes.push(...resolve(positional(rest.slice(1), new Set(["-b", "-B", "--reason"]))[0], base));
	if (sub === "clone") writes.push(...cloneWrites(rest, base, resolve));
	return writes;
}

function cloneWrites(rest: Token[], base: string, resolve: (token: Token | undefined, base?: string) => string[]): string[] {
	const [url, target] = positional(rest, CLONE_OPTIONS_WITH_VALUE);
	const name = target ?? (url && { word: url.word.replace(/\/+$|\.git$/g, "").split(/[/:]/).pop() ?? "", dynamic: url.dynamic });
	return resolve(name || undefined, base);
}

/** The absolute paths one command writes through git, mkdir, touch or sed -i, with `name` and `args` its words, run from `dir`. */
export function commandWrites(name: string, args: Token[], dir: string): string[] {
	const resolve = (token: Token | undefined, base = dir) => (token && !token.dynamic ? [path.resolve(base, homeWord(token.word))] : []);
	if (name === "tee") return operands(args).flatMap((token) => resolve(token));
	if (name === "cp" || name === "mv") return resolve(copyTarget(args));
	if (name === "git") return gitWrites(args, dir, resolve);
	if (name === "mkdir" || name === "touch") return operands(args).flatMap((token) => resolve(token));
	if (name === "sed" && args.some(({ word }) => /^-[a-zA-Z]*i|^--in-place/.test(word))) {
		const scripted = args.some(({ word }) => word === "-e" || word === "-f" || word.startsWith("--expression") || word.startsWith("--file"));
		return positional(args, new Set(["-e", "-f"])).slice(scripted ? 0 : 1).flatMap((token) => resolve(token));
	}
	return [];
}
