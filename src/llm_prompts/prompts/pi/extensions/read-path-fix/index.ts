// Fixes the path of a read call that names a missing file: expands ~ and a leading $TMPDIR or ${TMPDIR} (reads the TMPDIR env var), resolves a relative path against the shell cwd, and collapses a repeated directory run. Blocks a $TMPDIR path when TMPDIR is unset.
import { existsSync } from "node:fs";
import { homedir } from "node:os";
import { resolve } from "node:path";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { SHELL_CWD_KEY } from "../llm-prompts/shell/bash-cwd.ts";

const TMPDIR_PREFIX = /^\$\{TMPDIR\}|^\$TMPDIR(?![A-Za-z0-9_])/;

/** Returns the path with a leading ~, $TMPDIR or ${TMPDIR} expanded. */
export const expandPath = (path: string): string => {
	const tmp = process.env.TMPDIR;
	const home = path.replace(/^~(?=$|\/)/, () => homedir());
	return tmp ? home.replace(TMPDIR_PREFIX, () => tmp.replace(/\/$/, "")) : home;
};

/** Returns every path made by removing one directory run that appears twice back to back. */
export const collapseRepeats = (path: string): string[] => {
	const parts = path.split("/");
	const found: string[] = [];
	for (let size = 1; size * 2 <= parts.length; size++) {
		for (let i = 0; i + size * 2 <= parts.length; i++) {
			const run = parts.slice(i, i + size);
			if (run.some((part) => part === "")) continue;
			if (run.every((part, index) => part === parts[i + size + index])) found.push([...parts.slice(0, i), ...parts.slice(i + size)].join("/"));
		}
	}
	return found;
};

const findExisting = (path: string, depth = 3): string | undefined => {
	if (existsSync(path)) return path;
	if (depth === 0) return undefined;
	for (const next of collapseRepeats(path)) {
		const hit = findExisting(next, depth - 1);
		if (hit) return hit;
	}
	return undefined;
};

const shellCwd = (fallback: string): string => {
	const get = (globalThis as Record<symbol, unknown>)[SHELL_CWD_KEY];
	return (typeof get === "function" ? (get() as string) : undefined) || fallback;
};

/** Returns the path to read: the normalised path if it exists, else an existing repeat-free path, else undefined. */
const resolveRead = (expanded: string, cwd: string): string | undefined => {
	const full = resolve(cwd, expanded);
	return existsSync(full) ? full : findExisting(full);
};

export default function (pi: ExtensionAPI) {
	pi.on("tool_call", (event, ctx) => {
		const input = event.input as { path?: unknown };
		if (event.toolName !== "read" || typeof input.path !== "string") return;
		const expanded = expandPath(input.path);
		if (TMPDIR_PREFIX.test(expanded)) return { block: true, reason: "The path starts with a literal $TMPDIR and the TMPDIR variable is not set. Write the real absolute path instead." };
		input.path = resolveRead(expanded, shellCwd(ctx.cwd)) ?? expanded;
	});
}
