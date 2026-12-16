// Records the PRs a `fai-prompts watch gh-pr` call of the session names, so work's own notes do not repeat what that watch reports.

import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

const WATCH_PR = /\b(?:fai|llm)-prompts watch gh-pr\b/;

/** Adds each PR (`owner/repo#N`, lowercase) the `watch gh-pr` call `command` names to `watched`. */
export function noteWatch(watched: Set<string>, command: string): void {
	if (!WATCH_PR.test(command)) return;
	for (const [, repo, number] of command.matchAll(/([\w.-]+\/[\w.-]+)(?:#|\/pull\/)(\d+)/g)) watched.add(`${repo}#${number}`.toLowerCase());
}

/** The `lines` that name no PR in `watched`. */
export const dropWatched = (watched: Set<string>, lines: string[]): string[] => lines.filter((line) => ![...watched].some((pr) => line.toLowerCase().includes(pr)));

/** Starts noting the PRs the session's `watch gh-pr` calls name, and returns `dropWatched` over them. */
export function watchedPrs(pi: ExtensionAPI): (lines: string[]) => string[] {
	const watched = new Set<string>();
	pi.on("tool_call", (event) => {
		const { command } = event.input as { command?: string };
		if (command) noteWatch(watched, command);
	});
	return (lines) => dropWatched(watched, lines);
}
