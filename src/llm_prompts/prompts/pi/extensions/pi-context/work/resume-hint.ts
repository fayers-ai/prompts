import type { Run } from "../registry.ts";
import { staffedBy } from "../forks/steer/work-hint.ts";

/** The wake texts (see `WAKE_TEXT` in links.ts) that need a fork step, each with the remedy to add where the text names none. The other events need no fork: `work wait` on the PR covers them. */
const REMEDIES: [RegExp, string][] = [
	[/^failed CI/, "Fix the failing CI and push."],
	[/^had CI cancelled/, "Rerun the cancelled CI and fix any failure."],
	[/^is blocked/, "Find what blocks it and clear it."],
	[/^has a merge conflict/, ""],
	[/^(left the merge queue|failed its merge-queue checks)/, ""],
	[/^has made no progress/, "Check where it stands and finish it."],
	[/^has new comments/, "Answer them or fix what they ask, then push."],
	[/^has unresolved review findings/, ""],
];

/** The work ask keys that the `work: KEY: event` lines of `content` flag. */
const flagged = (content: string, keys: string[]): string[] =>
	keys.filter((key) => content.split("\n").some((line) => line.startsWith("work: ") && (line.startsWith(`work: ${key}: `) || line.includes(`, ${key}: `))));

/** The work ask keys that a `work: done KEY, KEY, its PRs merged.` line of `content` ended. */
const landed = (content: string): string[] => content.split("\n").flatMap((line) => line.match(/^work: done (.+?), its PRs merged\./)?.[1].split(", ") ?? []);

/** The `<ref> <wake text>` events of the ask `key` in the `work: KEY: ref text, KEY: ref text.` lines of `content`. */
const eventsOf = (content: string, key: string): string[] => {
	const marker = `${key}: `;
	return content.split("\n").filter((line) => line.startsWith("work: ")).flatMap((line) =>
		line.slice("work: ".length).replace(/\.$/, "").split(/, (?=[^\s,]+: )/).filter((item) => item.startsWith(marker)).map((item) => item.slice(marker.length)));
};

/** The fork task for the event `event` (`<ref> <wake text>`): the event and its remedy, or undefined where it needs no fork step. */
const taskFor = (event: string): string | undefined => {
	const [ref, ...rest] = event.split(" ");
	const text = rest.join(" ");
	const remedy = REMEDIES.find(([pattern]) => pattern.test(text));
	return remedy ? [`${ref} ${text}.`, remedy[1]].filter(Boolean).join(" ") : undefined;
};

/** `content` with a line after it per flagged ask whose one fork can be resumed: the exact `fork_resume` call that fixes the events that need a fork. */
export const withResumeHint = (content: string, runs: Run[]): string => {
	const keys = [...new Set(runs.filter((run) => !run.stub && run.work).map((run) => run.work as string))];
	const done = landed(content);
	const hints = flagged(content, keys.filter((key) => !done.includes(key))).flatMap((key) => {
		const staffer = staffedBy(runs, key);
		const tasks = eventsOf(content, key).flatMap((event) => taskFor(event) ?? []);
		return staffer && tasks.length ? [`work: ${key} is flagged and ${staffer.note}. Resume it now: fork_resume({ name: "${staffer.fork}", task: ${JSON.stringify(tasks.join(" "))} }).`] : [];
	});
	return [content, ...hints].join("\n");
};

/** The most automatic resumes of the fork that staffs one ask, per hour. */
export const MAX_AUTO_RESUMES = 2;
const HOUR_MS = 3_600_000;

/** A fork to resume for a flagged ask, with the task naming the flag event. */
export type AutoResume = { key: string; fork: string; task: string };

/**
 * Plans the automatic resume of the one fork that staffs each flagged ask in `content`, at most `MAX_AUTO_RESUMES` per ask per hour in `history` (resume times by ask key).
 * Returns the note with a line per resumed ask, plus the resume hint for each other flagged ask, and whether main must wake: not when every flagged ask is resumed.
 */
export const autoResume = (content: string, runs: Run[], history: Map<string, number[]>, now: number): { resumes: AutoResume[]; content: string; wakes: boolean } => {
	const keys = [...new Set(runs.filter((run) => !run.stub && run.work).map((run) => run.work as string))];
	const done = landed(content);
	const resumes: AutoResume[] = [];
	for (const key of flagged(content, keys.filter((key) => !done.includes(key)))) {
		const staffer = staffedBy(runs, key);
		const recent = (history.get(key) ?? []).filter((at) => now - at < HOUR_MS);
		if (!staffer || recent.length >= MAX_AUTO_RESUMES) continue;
		const event = content.split("\n").filter((line) => line.startsWith("work: ") && (line.startsWith(`work: ${key}: `) || line.includes(`, ${key}: `))).join(" ");
		history.set(key, [...recent, now]);
		resumes.push({ key, fork: staffer.fork, task: `handle this event on ${key}: ${event}` });
	}
	const handled = new Set(resumes.map((resume) => resume.key));
	const rest = withResumeHint(content, runs.filter((run) => !run.work || !handled.has(run.work)));
	const notes = resumes.map((resume) => `work: fork ${resume.fork} resumed for ${resume.key}.`);
	const flaggedKeys = flagged(content, keys.filter((key) => !done.includes(key)));
	return { resumes, content: [rest, ...notes].join("\n"), wakes: !(flaggedKeys.length > 0 && flaggedKeys.every((key) => handled.has(key))) };
};
