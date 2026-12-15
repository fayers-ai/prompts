// Deletes the env vars a pi session sets for itself and its delegates, so the TS tests see the same env in a pi shell as in CI. Gives each test process its own temp root, also used as its state home so a finished fork writes no ETA row to the real one, removed when it exits or is terminated. A killed run's root is swept by the next run. Opts every test process and its children out of telemetry. Reports a load average of zero, so forks never wait on the test machine's load.
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
const PI_SESSION_VARS = new Set([
	"PI_CACHE_RETENTION",
	"PI_CODING_AGENT_DIR",
	"PI_CODING_AGENT_SESSION_DIR",
	"PI_CONTEXT_CHECKPOINT_NUDGE",
	"PI_CONTEXT_CHILD",
	"PI_CONTEXT_FORK_MODE",
	"PI_CONTEXT_GATED",
	"PI_CONTEXT_MEMBERS_FILE",
	"PI_CONTEXT_ROLE",
	"PI_CONTEXT_RUN_ID",
	"PI_CONTEXT_SLOTS_DIR",
	"PI_CONTEXT_WORKTREE",
]);

export const isPiSessionVar = (key: string) => PI_SESSION_VARS.has(key) || /^PI_(SUBAGENT|SESSION)_/.test(key);

for (const key of Object.keys(process.env)) if (isPiSessionVar(key)) delete process.env[key];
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
