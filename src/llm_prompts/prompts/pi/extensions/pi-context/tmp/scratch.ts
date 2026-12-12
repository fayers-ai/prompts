import { existsSync, mkdtempSync, rmSync } from "node:fs";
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
	const kept = (globalThis as KeptHolder)[KEPT];
	if (kept && existsSync(kept)) {
		delete (globalThis as KeptHolder)[KEPT];
		env.TMPDIR = kept;
		return kept;
	}
	const dir = mkdtempSync(join(tempRoot(env), "pi-tmp-"));
	env.TMPDIR = dir;
	return dir;
}

const KEPT = Symbol.for("pi-context.scratchTmp.kept");
type KeptHolder = typeof globalThis & { [KEPT]?: string };

/** Remove the scratch dir on exit. A reload keeps it for the next instance, so a file a fork named in its reply is still there. */
export function removeScratchTmp(dir: string, reason?: string): void {
	if (reason === "reload") {
		(globalThis as KeptHolder)[KEPT] = dir;
		return;
	}
	rmSync(dir, { recursive: true, force: true });
}
