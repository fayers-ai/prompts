import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { basename, dirname, join } from "node:path";

/** The temp root, looking through a parent session's scratch dir that a child inherits in TMPDIR. */
export function tempRoot(env: NodeJS.ProcessEnv): string {
	const inherited = env.TMPDIR;
	if (inherited && basename(inherited).startsWith("pi-tmp-")) return dirname(inherited);
	return tmpdir();
}

/** Point `env.TMPDIR` at a new directory under the system temp dir, so each session and fork writes temp files apart. */
export function useScratchTmp(env: NodeJS.ProcessEnv = process.env): string {
	const dir = mkdtempSync(join(tempRoot(env), "pi-tmp-"));
	env.TMPDIR = dir;
	return dir;
}

export function removeScratchTmp(dir: string): void {
	rmSync(dir, { recursive: true, force: true });
}
