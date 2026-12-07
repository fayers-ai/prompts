import fs from "node:fs";
import path from "node:path";

const INSTALL_COMMANDS = { "pnpm-lock.yaml": "pnpm install --frozen-lockfile", "package-lock.json": "npm ci", "yarn.lock": "yarn install --frozen-lockfile", "bun.lock": "bun install --frozen-lockfile" };

/** A line naming the install command when the worktree has a lockfile but no node_modules, which a new worktree never has. */
export function packagesNote(dir: string): string {
	const command = !fs.existsSync(path.join(dir, "node_modules")) && Object.entries(INSTALL_COMMANDS).find(([lockfile]) => fs.existsSync(path.join(dir, lockfile)))?.[1];
	return command ? `Its node_modules is not installed: run \`${command}\` before you run tests.\n` : "";
}
