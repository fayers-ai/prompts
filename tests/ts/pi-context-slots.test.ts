import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { afterEach, describe, test } from "vitest";
import { forksAgentDir, tempDir, useEnv } from "./helpers.ts";
import { SLOT_POLL, Slots } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/forks/slots.ts";
import { MAX_LOAD_PER_CORE } from "./pi-context/config/settings-defaults.ts";

SLOT_POLL.ms = 100;

describe("Slots cache deadlines", () => {
	let dir: string;
	useEnv(() => ({ PI_CONTEXT_SLOTS_DIR: (dir = tempDir("slots")) }));
	afterEach(() => fs.rmSync(dir, { recursive: true }));

	test("waiting forks start in order of their live cache deadline, and forks without one or with an expired one start last", async () => {
		const root = new Slots(() => 1);
		const started: string[] = [];
		const [soon, late] = [Date.now() + 60_000, Date.now() + 120_000];
		let end!: () => void;
		const first = root.run(() => new Promise<void>((resolve) => (end = resolve)));
		const job = (name: string) => async () => void started.push(name);
		const runs = [root.run(job("expired"), undefined, false, 1), root.run(job("cold")), root.run(job("late"), undefined, false, late), root.run(job("soon"), undefined, false, soon)];
		const waitFile = fs.readdirSync(dir).find((name) => name.startsWith("wait-")) ?? "";
		assert.equal(fs.readFileSync(path.join(dir, waitFile), "utf8"), `${process.pid} ${soon} normal`);
		end();
		await Promise.all([first, ...runs]);
		assert.deepEqual(started, ["soon", "late", "expired", "cold"]);
	});

	test("a freed slot goes to this process's waiter at once when another process's waiter has a later deadline", async () => {
		const root = new Slots(() => 1);
		let end!: () => void;
		const first = root.run(() => new Promise<void>((resolve) => (end = resolve)));
		fs.writeFileSync(path.join(dir, "wait-other"), `${process.pid} ${Date.now() + 120_000}`);
		const soon = root.run(async () => Date.now(), undefined, false, Date.now() + 60_000);
		const freed = (end(), Date.now());
		await first;
		assert.ok((await soon) - freed < 500);
	});
});

const tick = () => new Promise((resolve) => setTimeout(resolve, 50));

describe("Slots priority and load", () => {
	let dir: string;
	useEnv(() => ({ PI_CONTEXT_SLOTS_DIR: (dir = tempDir("slots")) }));
	afterEach(() => fs.rmSync(dir, { recursive: true }));

	test("an urgent fork starts before queued normal and low forks, and takes one slot over the cap at most", async () => {
		const root = new Slots(() => 1, dir, () => 0);
		const started: string[] = [];
		const ends = new Map<string, () => void>();
		const job = (name: string) => () => new Promise<void>((resolve) => (started.push(name), ends.set(name, resolve)));
		const runs = [root.run(job("first")), root.run(job("low"), undefined, false, undefined, "low"), root.run(job("normal")), root.run(job("urgent"), undefined, false, undefined, "urgent")];
		assert.deepEqual(started, ["first", "urgent"]);
		assert.equal(root.full(false, "urgent"), true);
		for (const name of ["first", "urgent", "normal", "low"]) (ends.get(name)!(), await tick());
		await Promise.all(runs);
		assert.deepEqual(started, ["first", "urgent", "normal", "low"]);
	});

	test("normal forks wait while the load per core is over the limit and start once it drops, while urgent forks start at once", async () => {
		let load = MAX_LOAD_PER_CORE + 1;
		const root = new Slots(() => 2, dir, () => load);
		assert.equal(root.full(), true);
		const urgent = await root.run(async () => "urgent", undefined, false, undefined, "urgent");
		let started = false;
		const normal = root.run(async () => (started = true));
		await tick();
		assert.equal(started, false);
		load = 0;
		await normal;
		assert.equal(urgent, "urgent");
	});

	test("a freed slot is left for another process's urgent waiter even when this process's waiter has an earlier deadline", async () => {
		const root = new Slots(() => 1, dir, () => 0);
		let end!: () => void;
		const first = root.run(() => new Promise<void>((resolve) => (end = resolve)));
		fs.writeFileSync(path.join(dir, "wait-other"), `${process.pid} ${Date.now() + 120_000} urgent`);
		let started = false;
		const soon = root.run(async () => (started = true), undefined, false, Date.now() + 60_000);
		end();
		await first;
		await tick();
		assert.equal(started, false);
		fs.rmSync(path.join(dir, "wait-other"));
		await soon;
	});

	test("a fork waits while another process has a waiter queued ahead of it, and starts once that waiter leaves", async () => {
		const root = new Slots(() => 1, dir, () => 0);
		fs.writeFileSync(path.join(dir, "wait-other"), `${process.pid} Infinity urgent`);
		assert.equal(root.full(), true);
		let started = false;
		const normal = root.run(async () => (started = true), undefined, false, Date.now() + 60_000);
		await tick();
		assert.equal(started, false);
		fs.rmSync(path.join(dir, "wait-other"));
		await normal;
	});

	test("a normal fork that finds every regular slot taken after its check does not take the urgent slot over the cap", async () => {
		const limits = [2];
		const root = new Slots(() => limits.shift() ?? 1, dir, () => 0);
		fs.writeFileSync(path.join(dir, "0"), String(process.pid));
		let started = false;
		const normal = root.run(async () => (started = true));
		await tick();
		assert.equal(started, false);
		fs.rmSync(path.join(dir, "0"));
		await normal;
	});
});

describe("with maxLoadPerCore in forks.json", () => {
	useEnv(() => ({ PI_CODING_AGENT_DIR: forksAgentDir({ maxLoadPerCore: MAX_LOAD_PER_CORE + 2 }) }));

	test("forks start while the load per core is under it", () => assert.equal(new Slots(() => 2, tempDir("slots"), () => MAX_LOAD_PER_CORE + 1).full(), false));
});

describe("Slots.waitReason", () => {
	test("names the full pool, then the load, and nothing when a slot is free", async () => {
		let load = 0.2;
		const slots = new Slots(() => 1, tempDir("reason"), () => load);
		assert.equal(slots.waitReason(false, "normal", "reader"), undefined);
		let end!: () => void;
		const first = slots.run(() => new Promise<void>((resolve) => (end = resolve)));
		assert.equal(slots.waitReason(false, "normal", "reader"), "no reader slot (1/1)");
		assert.equal(slots.waitReason(false, "normal", "writer"), "no writer slot (1/1)");
		end();
		await first;
		load = 3;
		assert.match(slots.waitReason(false, "normal", "writer") ?? "", new RegExp(`^load 3\\.0/core over ${MAX_LOAD_PER_CORE}$`));
		assert.equal(slots.waitReason(false, "urgent", "writer"), undefined);
	});

	test("names the team cap and the urgent limit plus one", async () => {
		const slots = new Slots(() => 2, tempDir("reason-team"), () => 0.2);
		const ends: (() => void)[] = [];
		const hold = (team: boolean, priority: "normal" | "urgent" = "normal") => slots.run(() => new Promise<void>((resolve) => ends.push(resolve)), undefined, team, undefined, priority);
		const jobs = [hold(true)];
		assert.equal(slots.waitReason(true, "normal", "writer"), "no team slot (1/1)");
		assert.equal(slots.waitReason(false, "normal", "writer"), undefined);
		jobs.push(hold(false));
		assert.equal(slots.waitReason(false, "normal", "writer"), "no writer slot (2/2)");
		assert.equal(slots.waitReason(false, "urgent", "writer"), undefined);
		jobs.push(hold(false, "urgent"));
		assert.equal(slots.waitReason(false, "urgent", "writer"), "no writer slot (3/3)");
		for (const end of ends) end();
		await Promise.all(jobs);
	});

	test("a queued job is held back only by the waiters before it in the queue, equal ones included", () => {
		const soon = Date.now() + 60_000;
		const slots = new Slots(() => 2, tempDir("reason-self"), () => 0.2);
		const waiting = (slots as unknown as { waiting: object[] }).waiting;
		const entry = (tag: string) => ({ team: false, deadline: soon, priority: "normal", tag });
		waiting.push(entry("a"), entry("b"));
		assert.equal(slots.waitReason(false, "normal", "writer", soon, "a"), undefined);
		assert.equal(slots.waitReason(false, "normal", "writer", soon, "b"), "queued forks go first");
	});
});
