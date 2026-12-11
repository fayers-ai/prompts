import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const root = tmpdir();

/** Point `env.TMPDIR` at a new directory under the system temp dir, so each session and fork writes temp files apart. */
export function useScratchTmp(env: NodeJS.ProcessEnv = process.env): string {
	const dir = mkdtempSync(join(root, "pi-tmp-"));
	env.TMPDIR = dir;
	return dir;
}

export function removeScratchTmp(dir: string): void {
	rmSync(dir, { recursive: true, force: true });
}
