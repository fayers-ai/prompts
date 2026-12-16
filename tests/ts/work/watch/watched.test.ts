import assert from "node:assert/strict";
import { test } from "vitest";
import { dropWatched, noteWatch } from "../../../../src/llm_prompts/prompts/pi/extensions/pi-context/work/watch/watched.ts";

test("a PR a running watch gh-pr names no longer shows in the work note", () => {
	const watched = new Set<string>();
	noteWatch(watched, "fai-prompts watch gh-pr acme/app#12 --until merged");
	noteWatch(watched, "ls acme/app#99");
	const lines = ["a: acme/app#12 merged", "a: acme/app#99 merged", "a: acme/app#12 comments"];
	assert.deepEqual(dropWatched(watched, lines), ["a: acme/app#99 merged"]);
});

test("a watch given the PR URL covers the PR", () => {
	const watched = new Set<string>();
	noteWatch(watched, "llm-prompts watch gh-pr https://github.com/acme/app/pull/12");
	assert.deepEqual(dropWatched(watched, ["a: acme/app#12 merged"]), []);
});
