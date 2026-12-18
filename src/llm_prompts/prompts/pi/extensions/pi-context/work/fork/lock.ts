import fs from "node:fs";
import path from "node:path";

const STALE_MS = 30_000;
const WAIT_MS = 10_000;
const held = new Set<string>();

const lockOf = (file: string) => `${file}.lock`;

/** Takes the lock file next to the ask file, or returns false where another process holds it. A lock older than STALE_MS is taken over. */
function take(file: string): boolean {
	const lock = lockOf(file);
	try {
		fs.writeFileSync(lock, String(process.pid), { flag: "wx" });
		return true;
	} catch {
		try {
			if (Date.now() - fs.statSync(lock).mtimeMs > STALE_MS) fs.rmSync(lock, { force: true });
		} catch {}
		return false;
	}
}

const release = (file: string) => {
	held.delete(file);
	fs.rmSync(lockOf(file), { force: true });
};

const busy = (file: string) => new Error(`the work file is locked by another session: remove ${lockOf(file)} if no work call is running`);

/** Takes the lock, calling `pause` between tries, which may return a promise. Returns what `pause` returns once held. */
function claim(file: string, pause: () => void | Promise<void>): void | Promise<void> {
	fs.mkdirSync(path.dirname(file), { recursive: true });
	const until = Date.now() + WAIT_MS;
	const next = (): void | Promise<void> => {
		if (take(file)) return held.add(file) && undefined;
		if (Date.now() > until) throw busy(file);
		const paused = pause();
		return paused ? paused.then(next) : next();
	};
	return next();
}

/** Runs `run` while this process holds the lock file of `file`, so a fork and the lead never overwrite each other's rows. Runs at once where this process holds it already. */
export function withLockSync<T>(file: string, run: () => T): T {
	if (held.has(file)) return run();
	claim(file, () => void Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, 25));
	try {
		return run();
	} finally {
		release(file);
	}
}

/** Like `withLockSync` for a call that awaits. */
export async function withLock<T>(file: string, run: () => Promise<T>): Promise<T> {
	if (held.has(file)) return run();
	await claim(file, () => new Promise<void>((resolve) => setTimeout(resolve, 25)));
	try {
		return await run();
	} finally {
		release(file);
	}
}
