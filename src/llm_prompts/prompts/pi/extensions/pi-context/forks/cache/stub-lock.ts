// Locks a cold worker stub build across processes with a lock file that goes stale without refreshes.
import { randomUUID } from "node:crypto";
import fs from "node:fs";
import path from "node:path";

/** How long a stub lock lasts without a refresh before another build may take it, and the most time between a build's refreshes, which run at least five times per stale time. */
export const STUB_LOCK = { staleMs: 5 * 60_000, beatMs: 60_000 };
const STUB_POLL_MS = 100;

/** Takes the lock file and returns the owner token written into it, or undefined while another build holds it. Shortcut: two processes that both find a stale lock may both build, and the atomic publish keeps one stub, upgrade when builds run long enough to matter. */
export function lockStub(lock: string): string | undefined {
	fs.mkdirSync(path.dirname(lock), { recursive: true });
	for (let attempt = 0; attempt < 2; attempt++) {
		try {
			const token = randomUUID();
			const fd = fs.openSync(lock, "wx");
			fs.writeSync(fd, token);
			fs.closeSync(fd);
			return token;
		} catch (error) {
			if ((error as NodeJS.ErrnoException).code !== "EEXIST") throw error;
			const taken = fs.statSync(lock, { throwIfNoEntry: false });
			if (taken && Date.now() - taken.mtimeMs <= STUB_LOCK.staleMs) return undefined;
			fs.rmSync(lock, { force: true });
		}
	}
	return undefined;
}

/** Waits until the stub is published, or false once its lock is gone or stale without it, checking the stub once more as the build may publish it just before it unlocks. */
export async function awaitStub(dir: string, lock: string): Promise<boolean> {
	while (!fs.existsSync(dir)) {
		const taken = fs.statSync(lock, { throwIfNoEntry: false });
		if (!taken || Date.now() - taken.mtimeMs > STUB_LOCK.staleMs) return fs.existsSync(dir);
		await new Promise((resolve) => setTimeout(resolve, STUB_POLL_MS));
	}
	return true;
}
