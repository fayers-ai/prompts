import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { test } from "vitest";
import { lockStub, markStubQueued, stubQueued, unlockStub } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/forks/cache/stub-lock.ts";
import { tempDir } from "./helpers.ts";

test("a queued mark on a held lock is visible to a reader that only knows the lock path", () => {
	const lock = path.join(tempDir("stub-lock"), "stubs", "abc.lock");
	const token = lockStub(lock);
	assert.ok(token);
	assert.equal(stubQueued(lock), false);
	markStubQueued(lock, token, true);
	assert.equal(stubQueued(lock), true);
	markStubQueued(lock, token, false);
	assert.equal(stubQueued(lock), false);
});

test("unlocking clears the queued mark", () => {
	const lock = path.join(tempDir("stub-lock"), "stubs", "abc.lock");
	const token = lockStub(lock)!;
	markStubQueued(lock, token, true);
	unlockStub(lock, token);
	assert.equal(stubQueued(lock), false);
	const next = lockStub(lock)!;
	assert.equal(stubQueued(lock), false);
	unlockStub(lock, next);
});

test("a queued mark left by a lock that is gone does not count for the next owner", () => {
	const lock = path.join(tempDir("stub-lock"), "stubs", "abc.lock");
	const token = lockStub(lock)!;
	markStubQueued(lock, token, true);
	fs.rmSync(lock);
	const next = lockStub(lock)!;
	assert.equal(stubQueued(lock), false);
	unlockStub(lock, next);
});
