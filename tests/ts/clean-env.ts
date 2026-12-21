// Deletes every PI_ env var except the test opt-ins, so the TS tests see the same env in a pi shell as in CI. Deletes git's repository location vars, which `git rebase --exec` exports, so a test repo never resolves to the caller's repo. Gives each test process its own temp root, also used as its state home so a finished fork writes no ETA row to the real one, removed when it exits or is terminated. A killed run's root is swept by the next run. Opts every test process and its children out of telemetry. Reports a load average of zero, so forks never wait on the test machine's load.
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
// The integration test opt-ins, and the vars this file sets itself.
const KEPT_VARS = new Set(["PI_CONTEXT_INTEGRATION", "PI_CONTEXT_MODEL", "PI_CONTEXT_PI", "PI_CONTEXT_MIN_CACHE_RATIO", "PI_CONTEXT_STATE_DIR", "PI_CONTEXT_LOCK_WAIT_MS"]);

export const isPiSessionVar = (key: string) => key.startsWith("PI_") && !KEPT_VARS.has(key);

const GIT_LOCATION_VARS = ["GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_PREFIX", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY"];

for (const key of Object.keys(process.env)) if (isPiSessionVar(key) || GIT_LOCATION_VARS.includes(key)) delete process.env[key];
process.env.LLM_PROMPTS_NO_TELEMETRY = "1";
os.loadavg = () => [0, 0, 0];

const PREFIX = "llm-prompts-tests-";
const MAX_AGE_MS = 24 * 60 * 60 * 1000;
const isAlive = (pid: number) => {
	try {
		process.kill(pid, 0);
		return true;
	} catch (error) {
		return (error as NodeJS.ErrnoException).code !== "ESRCH";
	}
};
// Removes the temp roots of runs that were killed without a chance to clean up: their process is gone, or they are over a day old.
export const sweepStaleTempRoots = (base: string, now = Date.now()) => {
	for (const name of fs.readdirSync(base)) {
		if (!name.startsWith(PREFIX)) continue;
		const dir = path.join(base, name);
		try {
			const pid = /^(\d+)-/.exec(name.slice(PREFIX.length))?.[1];
			if (now - fs.statSync(dir).mtimeMs > MAX_AGE_MS || (pid !== undefined && !isAlive(Number(pid)))) fs.rmSync(dir, { recursive: true, force: true });
		} catch {
			// another run removed it first
		}
	}
};
sweepStaleTempRoots(os.tmpdir());
const tempRoot = fs.mkdtempSync(path.join(os.tmpdir(), `${PREFIX}${process.pid}-`));
process.env.TMPDIR = tempRoot;
process.env.XDG_STATE_HOME = path.join(tempRoot, "state");
process.env.PI_CONTEXT_STATE_DIR = path.join(tempRoot, "pi-context");
process.env.PI_CONTEXT_LOCK_WAIT_MS = "2000";
const removeTempRoot = () => fs.rmSync(tempRoot, { recursive: true, force: true });
process.on("exit", removeTempRoot);
for (const signal of ["SIGINT", "SIGTERM", "SIGHUP"] as const)
	process.once(signal, () => {
		removeTempRoot();
		process.kill(process.pid, signal);
	});
