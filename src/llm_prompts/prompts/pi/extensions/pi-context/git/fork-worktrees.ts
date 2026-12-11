import fs from "node:fs";
import path from "node:path";
import { stateDir } from "../state/dir.ts";

const HASH_SUFFIX = /-[0-9a-f]{8}$/;

/** One fork worktree path per `<repo>-<hash>` folder in pi-context's worktrees folder, so each repository with fork worktrees, such as the CI repository, shows up once. */
export function forkWorktreePaths(): string[] {
	const root = stateDir(undefined, "worktrees");
	const first = new Map<string, string>();
	for (const name of fs.readdirSync(root)) {
		const key = name.replace(HASH_SUFFIX, "");
		const slug = first.has(key) ? undefined : fs.readdirSync(path.join(root, name))[0];
		if (slug) first.set(key, path.join(root, name, slug));
	}
	return [...first.values()];
}
