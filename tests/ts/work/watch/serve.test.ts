import assert from "node:assert/strict";
import { EventEmitter } from "node:events";
import { afterEach, beforeEach, test } from "vitest";
import { runner } from "../../../../src/llm_prompts/prompts/pi/extensions/pi-context/work/proc/runner.ts";
import { serveWatch, stopServe } from "../../../../src/llm_prompts/prompts/pi/extensions/pi-context/work/proc/serve.ts";
import { useEnv } from "../../helpers.ts";

const original = { spawn: runner.spawn };
let adds: number;
let child: EventEmitter & { stdout: EventEmitter };
const send = (event: object) => child.stdout.emit("data", `${JSON.stringify(event)}\n`);
const wait = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));
useEnv({ PI_CONTEXT_STREAM_RETRY_MS: "20" });

beforeEach(() => {
	adds = 0;
	runner.spawn = (() => {
		const stdin = { on() {}, end() {}, write: (text: string) => { adds += text.split("\n").filter((line) => line.includes('"add"')).length; } };
		child = Object.assign(new EventEmitter(), { unref() {}, stdin, stdout: Object.assign(new EventEmitter(), { unref() {}, setEncoding() { return this; } }), stderr: Object.assign(new EventEmitter(), { setEncoding() { return this; } }) });
		return child;
	}) as unknown as typeof runner.spawn;
});
afterEach(() => (Object.assign(runner, original), stopServe()));

test("a watch serve dropped is added again after a wait that doubles until an event resets it", async () => {
	const errors: string[] = [];
	serveWatch({ source: "gh-pr", args: ["o/r#1"], onEvent() {}, onError: (text) => errors.push(text) }, new AbortController().signal);
	assert.equal(adds, 1);
	send({ id: "1", error: "x. Watch stopped." });
	await wait(30);
	assert.equal(adds, 2);
	send({ id: "1", error: "x. Watch stopped." });
	await wait(30);
	assert.equal(adds, 2);
	await wait(30);
	assert.equal(adds, 3);
	send({ id: "1", source: "gh-pr o/r#1", fields: { state: "OPEN" } });
	send({ id: "1", error: "x. Watch stopped." });
	await wait(30);
	assert.equal(adds, 4);
	assert.equal(errors.length, 3);
});
