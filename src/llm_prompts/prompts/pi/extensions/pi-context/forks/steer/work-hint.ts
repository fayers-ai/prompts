// Names the fork that staffs a work ask key, for the error that fork_resume or fork_steer gives when its name is a work ask key and not a fork.
import type { Run, Registry } from "../../registry.ts";

/** `. KEY is a work ask key, not a fork. Fork X staffs it.` for the newest run on the work ask `key`, else empty. */
export const workKeyHint = (runs: Run[], key: string): string => {
	const staffer = runs.filter((run) => !run.stub && run.work === key).at(-1);
	return staffer ? `. ${key} is a work ask key, not a fork. Fork ${staffer.name} staffs it.` : "";
};

/** `error` with the work key hint for `name` added to its message. */
export const withWorkKeyHint = (error: Error, runs: Run[], name: string): Error => new Error(`${error.message}${workKeyHint(runs, name)}`);

/** Makes the running fork `name` staff the work ask `work`. */
export const attachWork = (registry: Registry, name: string, work?: string) => {
	const running = work !== undefined && registry.live().find((live) => !live.stub && live.name === name);
	if (running) registry.update(running.id, { work });
};

/** The one fork that staffs the work ask `key`, when no fork is named `key` and exactly one fork name staffs it, with a note saying so. */
export const staffedBy = (runs: Run[], key: string): { fork: string; note: string } | undefined => {
	const real = runs.filter((run) => !run.stub);
	if (real.some((run) => run.name === key)) return undefined;
	const forks = [...new Set(real.filter((run) => run.work === key).map((run) => run.name))];
	return forks.length === 1 ? { fork: forks[0], note: `fork ${forks[0]} staffs ask ${key}` } : undefined;
};
