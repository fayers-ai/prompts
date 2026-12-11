import assert from "node:assert/strict";
import { describe, test } from "node:test";
import { answerEvent, askEvent, askLines, openAsks, type AskEvent } from "../../src/llm_prompts/prompts/pi/extensions/core/asks.js";
import { usageRow } from "../../src/llm_prompts/prompts/pi/extensions/core/status.js";

const pin = (events: AskEvent[], text: string): AskEvent[] => [...events, askEvent(events, { action: "add", text }).event!];

describe("shared ask store", () => {
	test("add assigns ids and resolve closes an ask", () => {
		const events = pin(pin([], "pick a name"), "ok to push?");
		assert.deepEqual(askLines(openAsks(events)), ["a1: pick a name", "a2: ok to push?"]);
		const resolved = askEvent(events, { action: "resolve", id: "a1" });
		assert.equal(resolved.confirmation, "ask a1 resolved");
		assert.deepEqual(askLines(openAsks([...events, resolved.event!])), ["a2: ok to push?"]);
		assert.equal(askEvent([...events, resolved.event!], { action: "add", text: "third" }).event!.id, "a3");
	});

	test("resolving an ask already resolved, such as by /answer, succeeds without a new event", () => {
		const events = pin([], "x");
		const again = askEvent([...events, { action: "resolve", id: "a1" }], { action: "resolve", id: "a1" });
		assert.deepEqual(again, { confirmation: "ask a1 already resolved" });
	});

	test("invalid calls throw", () => {
		const events = pin([], "x");
		assert.throws(() => askEvent(events, { action: "add" }), /add needs text/);
		assert.throws(() => askEvent(events, { action: "add", text: "y", id: "a1" }), /add assigns its own id/);
		assert.throws(() => askEvent(events, { action: "resolve", id: "zz" }), /unknown ask "zz". Open asks: a1$/);
		assert.throws(() => askEvent([], { action: "resolve", id: "zz" }), /unknown ask "zz". Open asks: none$/);
		assert.throws(() => askEvent(events, { action: "resolve", id: "a1", options: [{ title: "t" }] }), /options are only for add/);
	});
});

describe("asks tied to a PR", () => {
	const pinPr = (events: AskEvent[], pr: string): AskEvent[] => [...events, askEvent(events, { action: "add", text: "approve?", pr }).event!];

	test("a PR URL is stored as owner/repo#N", () => {
		const events = pinPr([], "https://github.com/acme/app/pull/7");
		assert.equal(openAsks(events)[0]!.pr, "acme/app#7");
	});

	test("a second open ask for the same PR is refused, a resolved one is not", () => {
		const events = pinPr([], "acme/app#7");
		assert.throws(() => askEvent(events, { action: "add", text: "again", pr: "https://github.com/acme/app/pull/7" }), /ask a1 already pins acme\/app#7: resolve it first/);
		assert.ok(askEvent([...events, { action: "resolve", id: "a1" }], { action: "add", text: "again", pr: "acme/app#7" }).event);
	});

	test("a bad pr throws", () => {
		assert.throws(() => askEvent([], { action: "add", text: "x", pr: "7" }), /pr must be owner\/repo#N or a GitHub PR URL/);
	});
});

describe("shared answer", () => {
	test("resolves the named ask and words the answer", () => {
		const events = pin(pin([], "pick a name"), "ok to push?");
		assert.deepEqual(answerEvent(events, "a2 yes, push\nnow"), { event: { action: "resolve", id: "a2" }, message: "Answer to a2: yes, push\nnow" });
	});

	test("throws without text, for an unknown id and with no open ask", () => {
		const events = pin([], "x");
		assert.throws(() => answerEvent(events, ""), /usage: \/answer <id> <text>\. Open asks: a1: x/);
		assert.throws(() => answerEvent(events, "a1"), /usage: \/answer <id> <text>/);
		assert.throws(() => answerEvent(events, "zz hi"), /unknown ask "zz". Open asks: a1$/);
		assert.throws(() => answerEvent([], "a1 hi"), /no pending asks/);
	});
});

describe("shared usage row", () => {
	test("shows the context percent and the cache state", () => {
		assert.equal(usageRow({ context: { percent: 12 }, promptCache: { isWarm: true, expiresAt: 150_000 } }, 0), "ctx 12% | cache: warm 3m");
		assert.equal(usageRow({ context: {} }, 0), "ctx - | cache: none");
		assert.equal(usageRow({ context: { percent: 1 }, promptCache: { isWarm: false } }, 0), "ctx 1% | cache: cold");
	});
});
