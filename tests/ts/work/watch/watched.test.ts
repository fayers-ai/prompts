import assert from "node:assert/strict";
import { test } from "vitest";
import { dropWatched, useWatched, watchedPrs } from "../../../../src/llm_prompts/prompts/pi/extensions/pi-context/work/watch/watched.ts";

test("a PR a watch gh-pr names no longer shows in the work note", () => {
	const prs = watchedPrs(["fai-prompts watch gh-pr acme/app#12 --until merged", "ls acme/app#99"]);
	assert.deepEqual(dropWatched(prs, ["a: acme/app#12 merged", "a: acme/app#99 merged"]), ["a: acme/app#99 merged"]);
});

test("a watch given the PR URL covers the PR", () => {
	assert.deepEqual(dropWatched(watchedPrs(["llm-prompts watch gh-pr https://github.com/acme/app/pull/12"]), ["a: acme/app#12 merged"]), []);
});

test("a bare target takes the --repo of the watch", () => {
	const prs = watchedPrs(["fai-prompts watch gh-pr 12 --repo acme/app --until merged", "fai-prompts watch gh-pr --repo acme/app --until merged 13 --timeout 60"]);
	assert.deepEqual(dropWatched(prs, ["a: acme/app#12 merged", "a: acme/app#13 merged", "a: acme/app#14 merged"]), ["a: acme/app#14 merged"]);
});

test("a watched PR does not hide a note about a PR whose number starts with the same digits", () => {
	const lines = ["a: acme/app#123 merged", "a: xacme/app#12 merged"];
	assert.deepEqual(dropWatched(watchedPrs(["fai-prompts watch gh-pr acme/app#12 --until merged"]), lines), lines);
});

test("a comment note stays unless the watch asks for comments", () => {
	const line = ["a: acme/app#12 has new comments"];
	assert.deepEqual(dropWatched(watchedPrs(["fai-prompts watch gh-pr acme/app#12 --until update"]), line), line);
	assert.deepEqual(dropWatched(watchedPrs(["fai-prompts watch gh-pr acme/app#12 --until update --until comments"]), line), []);
	assert.deepEqual(dropWatched(watchedPrs(["fai-prompts watch gh-pr acme/app#12 --until changed:comments"]), line), []);
});

test("a watch hides only the notes its --until reports", () => {
	const lines = ["a: acme/app#12 merged", "a: acme/app#12 failed CI", "a: acme/app#12 is blocked"];
	assert.deepEqual(dropWatched(watchedPrs(["fai-prompts watch gh-pr acme/app#12 --until merged"]), lines), lines.slice(1));
	assert.deepEqual(dropWatched(watchedPrs(["fai-prompts watch gh-pr acme/app#12 --until ci --until blocked"]), lines), lines.slice(0, 1));
	assert.deepEqual(dropWatched(watchedPrs(["fai-prompts watch gh-pr acme/app#12 --until ci=pass"]), lines), lines);
	assert.deepEqual(dropWatched(watchedPrs(["fai-prompts watch gh-pr acme/app#12"]), lines), lines.slice(1));
});

test("a review watch keeps the note that Work waits on the user's approval", () => {
	const lines = ["a: acme/app#12 waits on the user's approval", "a: acme/app#12 has unresolved review findings"];
	assert.deepEqual(dropWatched(watchedPrs(["fai-prompts watch gh-pr acme/app#12 --until update"]), lines), lines.slice(0, 1));
});

test("a watch over an author names no PR, so every note stays", () => {
	const lines = ["a: acme/app#12 has new comments"];
	assert.deepEqual(dropWatched(watchedPrs(["fai-prompts watch gh-pr --author @me --repo acme/app --until update"]), lines), lines);
});

const fakePi = () => {
	const on = new Map<string, (event: never) => void>();
	const pi = { on: (name: string, fn: (event: never) => void) => on.set(name, fn), events: { on: (name: string, fn: (event: never) => void) => on.set(name, fn) } };
	return { pi: pi as never, fire: (name: string, event: object) => on.get(name)?.(event as never) };
};
const lines = ["a: acme/app#12 merged"];

test("a foreground watch covers its PR until its call ends", () => {
	const { pi, fire } = fakePi();
	const drop = useWatched(pi);
	fire("tool_call", { toolName: "bash", toolCallId: "c1", input: { command: "fai-prompts watch gh-pr acme/app#12 --until merged" } });
	assert.deepEqual(drop(lines), []);
	fire("tool_result", { toolCallId: "c1" });
	assert.deepEqual(drop(lines), lines);
});

test("a background watch covers its PR until the process ends, and a process start call alone covers nothing", () => {
	const { pi, fire } = fakePi();
	const drop = useWatched(pi);
	fire("tool_call", { toolName: "process", toolCallId: "c2", input: { command: "fai-prompts watch gh-pr acme/app#12" } });
	assert.deepEqual(drop(lines), lines);
	fire("processes:started", { id: "p1", command: "fai-prompts watch gh-pr acme/app#12" });
	assert.deepEqual(drop(lines), []);
	fire("processes:ended", { id: "p1" });
	assert.deepEqual(drop(lines), lines);
});
