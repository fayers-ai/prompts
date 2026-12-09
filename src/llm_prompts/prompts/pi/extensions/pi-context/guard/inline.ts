// Decides which shell commands and reads the pi-context inline-work guard does not count.

export const QUOTED = /'[^']*'|"(?:\\.|[^"\\])*"/g;
const HEREDOC = /<<-?\s*(['"]?)(\w+)\1[^\n]*\n[\s\S]*?\n\s*\2(?=[\s)]|$)/g;
const FILE_WRITE = /^(?![\s\S]*[<>]\()(?:cat|echo|printf)\b[^$`]*>/;

/** Whether every part of the shell command, other than a `cd`, starts with one of `prefixes` or is a file write before such a part. Heredoc bodies and quoted text do not split it. */
export function onlyRuns(command: string, prefixes: string[]): boolean {
	const parts = command.replace(HEREDOC, "<<$2").replace(QUOTED, "''").split(/&&|\|\||[;|\n]/).map((part) => part.trim()).filter((part) => part && !/^cd(\s|$)/.test(part));
	const runs = parts.map((part) => prefixes.some((prefix) => part === prefix || part.startsWith(`${prefix} `)));
	const last = runs.lastIndexOf(true);
	return /\S/.test(command) && parts.every((part, index) => runs[index] || (index < last && FILE_WRITE.test(part)));
}

/** The words of `text`, stripped of quotes and trailing punctuation. */
export const words = (text: string): string[] => text.split(/\s+/).map((word) => word.replace(/^[`'"(<[@]+|[`'")>\],.:;!?]+$/g, ""));

/** The words of `text` that may name a file, also without a grep-style `:<line>:` suffix. */
export const pathWords = (text: string): string[] => words(text).flatMap((named) => (/[./]/.test(named) ? [named, named.split(":")[0]] : []));

/** The result refs that `text` names. */
export const resultRefs = (text: string): string[] => [...text.matchAll(/\brc-[\w./-]*\w/g)].map(([ref]) => ref);

/** The string values in `value`, except those of an `action` key. */
export const inputStrings = (value: unknown, key = ""): string[] =>
	typeof value === "string" ? (key === "action" ? [] : [value]) : Array.isArray(value) ? value.flatMap((item) => inputStrings(item, key)) : value && typeof value === "object" ? Object.entries(value).flatMap(([name, item]) => inputStrings(item, name)) : [];
