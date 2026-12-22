// Keeps the parameters of a fork that failed before it started, so fork_resume with no task starts it again as the same fork call.
import fs from "node:fs";

const kept = new Map<string, unknown>();

/** Removes `files`, keeps `params` for `name` and returns `error` with the way to retry it. */
export function keepFailedStart(name: string, params: unknown, files: string, error: unknown): Error {
	fs.rmSync(files, { recursive: true, force: true });
	kept.set(name, { ...(params as object), name });
	const reason = error instanceof Error ? error.message : String(error);
	return new Error(`${reason}. Fork ${name} did not start. Fix that, then call fork_resume ${name} with no task to retry it as the same fork call`);
}

/** The parameters kept for `name`, removed so a retry that fails again keeps them anew. */
export function takeRetry(name: string): unknown {
	const params = kept.get(name);
	kept.delete(name);
	return params;
}

export const hasRetry = (name: string): boolean => kept.has(name);

/** The names with kept parameters, whose forks did not start. */
export const retryNames = (): string[] => [...kept.keys()];

/** Forgets the parameters kept for `name`, as a new fork now has that name. */
export const clearRetry = (name: string): void => void kept.delete(name);

/** The line that says fork `name` did not start and how to retry it. */
export const retryText = (name: string): string => `${name} did not start. Call fork_resume ${name} with no task to retry it as the same fork call`;
