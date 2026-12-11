// Finds the symlinks a shell command makes (ln -s, cp -s) whose target lies outside the worktree, so the writer guard can block them.
import path from "node:path";
import { homeWord, tokenize, withoutAssignments, type Token } from "./shell-writes.ts";

const SEPARATORS = new Set([";", "&&", "||", "|", "&", "\n", "(", ")", "{", "}"]);
const MAKES_LINKS = { ln: /^(?:-[a-zA-Z]*s[a-zA-Z]*|--symbolic)$/, cp: /^(?:-[a-zA-Z]*s[a-zA-Z]*|--symbolic-link)$/ } as const;

/** The link targets (what the link points at) and the link paths of one ln or cp command, or undefined when it makes no symlink. */
function links(words: Token[]): { targets: Token[]; link?: Token } | undefined {
	const [name, ...args] = withoutAssignments(words);
	const flags = MAKES_LINKS[name?.word as keyof typeof MAKES_LINKS];
	if (!flags || !args.some(({ word }) => flags.test(word))) return undefined;
	const operands = args.filter(({ word }) => !word.startsWith("-"));
	if (args.some(({ word }) => word === "-t" || word.startsWith("--target-directory"))) return { targets: operands.slice(1) };
	return name.word === "ln" && operands.length === 1 ? { targets: operands } : { targets: operands.slice(0, -1), link: operands.at(-1) };
}

/** The symlink targets in `command` that point outside `worktree`, as written. A target holding a variable cannot be resolved, so it counts as outside. */
export function symlinkEscapes(command: string, cwd: string, worktree: string): string[] {
	const tokens = tokenize(command) ?? [];
	const escapes: string[] = [];
	let words: Token[] = [];
	const end = () => {
		const found = links(words);
		words = [];
		for (const target of found?.targets ?? []) {
			const linkDir = found?.link && !found.link.dynamic ? path.dirname(path.resolve(cwd, homeWord(found.link.word))) : cwd;
			const resolved = path.resolve(linkDir, homeWord(target.word));
			if (target.dynamic || !(resolved === worktree || resolved.startsWith(worktree + path.sep))) escapes.push(target.word);
		}
	};
	for (const token of tokens) {
		if (token.op && SEPARATORS.has(token.word)) end();
		else if (!token.op) words.push(token);
	}
	end();
	return escapes;
}
