// Publishes the session prefix of the first cold worker for a stub key as that key's stub, while the worker runs, under the stub's lock.
import fs from "node:fs";
import path from "node:path";
import { STUB_PREFIX_FILE } from "../../bridge.ts";
import { isLive, type Registry, type Run, sessionFileOf } from "../../registry.ts";
import { readText } from "../report.ts";
import { publishPrefix } from "../stub.ts";
import { markStubQueued, STUB_LOCK, unlockStub } from "./stub-lock.ts";

const POLL_MS = 250;

/** Holds `lock` for the run `runId`: marks it queued while it waits for a slot, refreshes the lock, and as soon as the run has sent its first request and saved its session, publishes the system prompt, tools and a header-only session to `dir` and unlocks. Unlocks too when the run ends first. The caller passes the run's id once its fork has started. */
export function publishFirstWorker(registry: Registry, runId: () => string | undefined, dir: string, lock: string, token: string, onError: (error: unknown) => void): void {
	let stop = () => {};
	let refreshed = 0;
	const done = () => {
		stop();
		unlockStub(lock, token);
	};
	const beat = () => {
		if (Date.now() - refreshed <= Math.min(STUB_LOCK.beatMs, STUB_LOCK.staleMs / 5)) return;
		refreshed = Date.now();
		fs.utimesSync(lock, new Date(), new Date());
	};
	const check = () => {
		try {
			if (readText(lock) !== token) return stop();
			const run: Run | undefined = registry.get(runId() ?? "");
			if (run) markStubQueued(lock, token, !!run.queued && isLive(run));
			beat();
			if (run?.files && sessionFileOf(run.files, true) && fs.existsSync(path.join(run.files, STUB_PREFIX_FILE))) {
				publishPrefix(run.files, dir);
				return done();
			}
			if (run && !isLive(run)) done();
		} catch (error) {
			onError(error);
			done();
		}
	};
	const watching = registry.onChange(check);
	const poll = setInterval(check, POLL_MS).unref();
	stop = () => {
		clearInterval(poll);
		watching();
	};
}
