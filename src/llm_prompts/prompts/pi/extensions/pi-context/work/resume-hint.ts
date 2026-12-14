import type { Run } from "../registry.ts";
import { staffedBy } from "../forks/steer/work-hint.ts";

/** The work ask keys that the `work: KEY: event` lines of `content` flag. */
const flagged = (content: string, keys: string[]): string[] =>
	keys.filter((key) => content.split("\n").some((line) => line.startsWith("work: ") && (line.startsWith(`work: ${key}: `) || line.includes(`, ${key}: `))));

/** The work ask keys that a `work: done KEY, KEY, its PRs merged.` line of `content` ended. */
const landed = (content: string): string[] => content.split("\n").flatMap((line) => line.match(/^work: done (.+?), its PRs merged\./)?.[1].split(", ") ?? []);

/** `content` with a line after it per flagged ask whose one fork can be resumed: the exact `fork_resume` call that fixes the flag. */
export const withResumeHint = (content: string, runs: Run[]): string => {
	const keys = [...new Set(runs.filter((run) => !run.stub && run.work).map((run) => run.work as string))];
	const done = landed(content);
	const hints = flagged(content, keys.filter((key) => !done.includes(key))).flatMap((key) => {
		const staffer = staffedBy(runs, key);
		return staffer ? [`work: ${key} is flagged and ${staffer.note}. Resume it now: fork_resume({ name: "${staffer.fork}", task: "fix the flag on ${key}" }).`] : [];
	});
	return [content, ...hints].join("\n");
};
