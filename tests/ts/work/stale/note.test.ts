import assert from "node:assert/strict";
import { test } from "vitest";
import { staleMessage } from "../../../../src/llm_prompts/prompts/pi/extensions/pi-context/work/stale/note.ts";

test("the stale note does not offer work wait to an ask already waiting on its PR", () => {
	const note = staleMessage([{ key: "a", reason: "idle", pr: true, waitable: true, waiting: true }]);
	assert.doesNotMatch(note, /work wait/);
});

test("the stale note offers work wait to a waitable ask with an open PR", () => {
	assert.match(staleMessage([{ key: "a", reason: "idle", pr: true, waitable: true }]), /`work wait a on pr`/);
});

test("the stale note names work wait on pr per key, and bare work wait only for a pinned ask", () => {
	const note = staleMessage([{ key: "a", reason: "idle", waitable: true }, { key: "b", reason: "idle", pinned: true }, { key: "c", reason: "idle" }]);
	assert.match(note, /`work wait a on pr`/);
	assert.match(note, /`work wait b`/);
	assert.doesNotMatch(note, /`work wait c/);
});

test("the stale note links every ask without a link and skips loose forks", () => {
	const note = staleMessage([{ key: "loose forks", reason: "x", loose: true }, { key: "a", reason: "idle" }, { key: "b", reason: "idle" }]);
	assert.match(note, /`work link a <ref>`/);
	assert.match(note, /`work link b <ref>`/);
	assert.doesNotMatch(note, /work link loose/);
});
