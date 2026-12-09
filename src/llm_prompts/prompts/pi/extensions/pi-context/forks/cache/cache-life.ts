// Decides whether a prompt prefix is still in the provider's cache, from when a request last used it, kept as the mtime of a file or directory.
import fs from "node:fs";

/** How long a prefix stays cached unused: copies of an OpenAI Responses provider stub read it 31 minutes after their last use and missed it after 39. */
export const CACHE_LIFE_MS = 30 * 60_000;

/** Whether `file` exists and was marked used within `CACHE_LIFE_MS`, marking it used now when it was. With `clearStale`, which only the holder of its lock passes, removes a stale one so a new one can take its place. */
export function warmMark(file: string, clearStale = false, now = Date.now()): boolean {
	const stat = fs.statSync(file, { throwIfNoEntry: false });
	if (stat && now - stat.mtimeMs <= CACHE_LIFE_MS) {
		fs.utimesSync(file, new Date(now), new Date(now));
		return true;
	}
	if (stat && clearStale) fs.rmSync(file, { recursive: true, force: true });
	return false;
}
