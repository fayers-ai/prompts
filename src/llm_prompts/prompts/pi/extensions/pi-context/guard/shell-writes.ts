// Lists the paths a shell command writes through redirects, tee, cp and mv, so the writer guard can check them.
import os from "node:os";
import path from "node:path";

export type Token = { word: string; op?: boolean; dynamic?: boolean };

const OPERATOR = /^(?:\d*>>?&?|&>>?|<<-?|<|&&|\|\||[;|&\n(){}])/;
const SEPARATORS = new Set([";", "&&", "||", "|", "&", "\n", "(", ")", "{", "}"]);

type Heredoc = { end: string; tabs: boolean };

/** The index of the newline that ends the heredoc bodies starting after the newline at `newline`, or the end of `command`. The index after `newline` when there are none. */
function skipHeredocs(command: string, newline: number, heredocs: Heredoc[]): number {
	if (!heredocs.length) return newline + 1;
	const lines = command.slice(newline + 1).split("\n");
	let skipped = 0;
	for (const { end, tabs } of heredocs) {
		const stop = lines.findIndex((line, index) => index >= skipped && (tabs ? line.replace(/^\t+/, "") : line) === end);
		skipped = stop === -1 ? lines.length : stop + 1;
	}
	return newline + lines.slice(0, skipped).join("\n").length + 1;
}

/** Reads the word at `start`, joining its quoted parts. Undefined on an unclosed quote. */
function readWord(command: string, start: number): { token: Token; next: number } | undefined {
	let word = "";
	let dynamic = false;
	let i = start;
	while (i < command.length && !/[\s;|&<>(){}]/.test(command[i])) {
		const char = command[i];
		if (char === "'" || char === '"') {
			const close = command.indexOf(char, i + 1);
			if (close === -1) return undefined;
			const inner = command.slice(i + 1, close);
			dynamic ||= char === '"' && /[$`]/.test(inner);
			word += inner;
			i = close + 1;
			continue;
		}
		dynamic ||= char === "$" || char === "`";
		word += char === "\\" ? (command[i + 1] ?? "") : char;
		i += char === "\\" ? 2 : 1;
	}
	return { token: { word, dynamic }, next: i };
}

/** Adds the word at `start` to `tokens`, noting a heredoc it ends the marker of, and returns the index after it. Undefined on an unclosed quote. */
function pushWord(command: string, start: number, tokens: Token[], heredocs: Heredoc[]): number | undefined {
	const read = readWord(command, start);
	if (!read) return undefined;
	const previous = tokens.at(-1);
	if (previous?.op && previous.word.startsWith("<<")) heredocs.push({ end: read.token.word, tabs: previous.word === "<<-" });
	tokens.push(read.token);
	return read.next;
}

/** Splits `command` into words and operators, dropping heredoc bodies. A word holding `$` or a backtick outside single quotes is `dynamic`. */
export function tokenize(command: string): Token[] | undefined {
	const tokens: Token[] = [];
	const heredocs: Heredoc[] = [];
	let i = 0;
	while (i < command.length) {
		const op = command.slice(i).match(OPERATOR)?.[0];
		if (/[ \t]/.test(command[i])) i++;
		else if (op) {
			tokens.push({ word: op, op: true });
			i = op === "\n" ? skipHeredocs(command, i, heredocs.splice(0)) : i + op.length;
		} else {
			const next = pushWord(command, i, tokens, heredocs);
			if (next === undefined) return undefined;
			i = next;
		}
	}
	return tokens;
}

/** `words` without the leading `NAME=value` assignments that come before a command name. */
export const withoutAssignments = (words: Token[]) => words.slice(Math.max(0, words.findIndex(({ word }) => !/^[A-Za-z_]\w*=/.test(word))));

export const homeWord = (word: string) => word.replace(/^(?:~|\$HOME|\$\{HOME\})(?=\/|$)/, os.homedir());

/** The operands of a cp or mv that it writes: its `-t` directory, else its last operand when it has two or more. */
function copyTarget(args: Token[]): Token | undefined {
	const flagged = args.findIndex(({ word }) => word === "-t" || word === "--target-directory");
	if (flagged !== -1) return args[flagged + 1];
	const joined = args.find(({ word }) => word.startsWith("--target-directory="));
	if (joined) return { ...joined, word: joined.word.slice("--target-directory=".length) };
	const operands = args.filter(({ word }) => !word.startsWith("-"));
	return operands.length >= 2 ? operands.at(-1) : undefined;
}

/** Whether redirect operator `op` writes a file: `>&` only when its target is not a descriptor. */
const isFileRedirect = (op: string, target?: Token) => op.includes(">") && (!op.endsWith("&") || (op === ">&" && !/^(?:\d+-?|-)$/.test(target?.word ?? "-")));

/** The absolute paths `command` writes, run from `cwd`, following `cd` between commands and undoing it when a subshell or substitution closes. Undefined on an unclosed quote. */
export function shellWrites(command: string, cwd: string): string[] | undefined {
	const tokens = tokenize(command.replace(/\$\{HOME\}|\$HOME/g, "~"));
	if (!tokens) return undefined;
	const writes: string[] = [];
	let dir = cwd;
	const outerDirs: string[] = [];
	let words: Token[] = [];
	const resolve = (token: Token | undefined) => (token && !token.dynamic ? [path.resolve(dir, homeWord(token.word))] : []);
	const endCommand = (separator?: string) => {
		const [name, ...args] = withoutAssignments(words);
		if (name?.word === "cd") dir = resolve(args[0] ?? { word: "~" })[0] ?? dir;
		if (name?.word === "tee") writes.push(...args.filter(({ word }) => !word.startsWith("-")).flatMap(resolve));
		if (name?.word === "cp" || name?.word === "mv") writes.push(...resolve(copyTarget(args)));
		if (separator === "(") outerDirs.push(dir);
		if (separator === ")") dir = outerDirs.pop() ?? dir;
		words = [];
	};
	for (let i = 0; i < tokens.length; i++) {
		const token = tokens[i];
		if (token.op && SEPARATORS.has(token.word)) endCommand(token.word);
		else if (token.op && !tokens[i + 1]?.op) {
			const target = tokens[++i];
			if (isFileRedirect(token.word, target)) writes.push(...resolve(target));
		} else if (!token.op) words.push(token);
	}
	endCommand();
	return writes;
}
