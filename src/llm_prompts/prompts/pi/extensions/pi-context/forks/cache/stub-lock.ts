// Locks a cold worker stub build across processes with a lock file that goes stale without refreshes, which never goes stale for the process that holds it.
import { randomUUID } from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { warmMark } from "./cache-life.ts";

/** How long a stub lock lasts without a refresh before another build may take it, and the most time between a build's refreshes, which run at least five times per stale time. */
export const STUB_LOCK = { staleMs: 5 * 60_000, beatMs: 60_000 };
const STUB_POLL_MS = 100;

/** The token written into the lock, or undefined once it is gone. */
const ownerOf = (lock: string): string | undefined => {
	try {
		return fs.readFileSync(lock, "utf8");
	} catch {
		return undefined;
	}
};

/** The owner token of each stub lock this process holds, whose build no event loop stall can make stale. */
const heldStubLocks = new Map<string, string>();

/** Whether the lock went unrefreshed for longer than its stale time and this process does not hold it. */
const isStale = (lock: string, taken: fs.Stats): boolean => Date.now() - taken.mtimeMs > STUB_LOCK.staleMs && ownerOf(lock) !== heldStubLocks.get(lock);

/** The file beside the lock that holds the owner token while the owner's stub run waits for a slot. */
const queuedMark = (lock: string): string => `${lock}.queued`;

/** Sets whether the build that holds the lock waits for a slot, so other processes can see it. */
export function markStubQueued(lock: string, token: string, queued: boolean): void {
	if (ownerOf(lock) !== token) return;
	if (queued) fs.writeFileSync(queuedMark(lock), token);
	else fs.rmSync(queuedMark(lock), { force: true });
}

/** Whether the live, current owner of the lock marked its build as waiting for a slot. */
export function stubQueued(lock: string): boolean {
	const taken = fs.statSync(lock, { throwIfNoEntry: false });
	const owner = ownerOf(lock);
	return !!taken && !isStale(lock, taken) && owner !== undefined && ownerOf(queuedMark(lock)) === owner;
}

/** Removes the lock where it still holds this build's token. */
export function unlockStub(lock: string, token: string): void {
	if (heldStubLocks.get(lock) === token) heldStubLocks.delete(lock);
	if (ownerOf(lock) === token) fs.rmSync(queuedMark(lock), { force: true });
	if (ownerOf(lock) === token) fs.rmSync(lock, { force: true });
}

/** Takes the lock file and returns the owner token written into it, or undefined while another build holds it. Shortcut: two processes that both find a stale lock may both build, and the atomic publish keeps one stub, upgrade when builds run long enough to matter. */
export function lockStub(lock: string): string | undefined {
	fs.mkdirSync(path.dirname(lock), { recursive: true });
	for (let attempt = 0; attempt < 2; attempt++) {
		try {
			const token = randomUUID();
			const fd = fs.openSync(lock, "wx");
			fs.writeSync(fd, token);
			fs.closeSync(fd);
			heldStubLocks.set(lock, token);
			return token;
		} catch (error) {
			if ((error as NodeJS.ErrnoException).code !== "EEXIST") throw error;
			const taken = fs.statSync(lock, { throwIfNoEntry: false });
			if (taken && !isStale(lock, taken)) return undefined;
			fs.rmSync(lock, { force: true });
		}
	}
	return undefined;
}

/** Waits until the stub is published within its cache lifetime, so a stale one the build has yet to remove does not count, or false once its lock is gone or stale without it, checking the stub once more as the build may publish it just before it unlocks. */
export async function awaitStub(dir: string, lock: string): Promise<boolean> {
	while (!warmMark(dir)) {
		const taken = fs.statSync(lock, { throwIfNoEntry: false });
		if (!taken || isStale(lock, taken)) return warmMark(dir);
		await new Promise((resolve) => setTimeout(resolve, STUB_POLL_MS));
	}
	return true;
}
