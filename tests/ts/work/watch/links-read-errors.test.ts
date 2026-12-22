import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { EventEmitter } from "node:events";
import { afterEach, beforeEach, describe, test } from "vitest";
import { runner } from "../../../../src/llm_prompts/prompts/pi/extensions/pi-context/work/proc/runner.ts";
import { stopServe } from "../../../../src/llm_prompts/prompts/pi/extensions/pi-context/work/proc/serve.ts";
import { tempDir, useEnv } from "../../helpers.ts";
import { load } from "../helpers.ts";

const STREAM_DEADLINE_MS = 5000;

describe("work link read failures", () => {
	const bin = tempDir("work-read-errors-bin");
	const ghFailure = path.join(bin, "gh-failure");
	fs.writeFileSync(path.join(bin, "gh"), `#!/bin/sh\n[ -f ${ghFailure} ] && { cat ${ghFailure} >&2; exit 1; }\necho ok\n`, { mode: 0o755 });
	useEnv(() => ({ PI_CONTEXT_CHILD: undefined, PI_CONTEXT_STREAM_RETRY_MS: "50", PATH: `${bin}${path.delimiter}${process.env.PATH}` }));

	let lines = "";
	let failure = "";
	let streams = 0;
	let lastId = "";
	let waiting: { count: number; resolve: () => void } | undefined;
	const original = { execFile: runner.execFile, spawn: runner.spawn };
	const fail = (stdout: string, stderr: string, code: number) => Object.assign(new Error(stderr || `exit ${code}`), { stdout, stderr, code });
	const open = new Set<EventEmitter & { stderr: EventEmitter; stdout: EventEmitter }>();
	const end = (child: EventEmitter & { stderr: EventEmitter; stdout: EventEmitter }, error: string) => {
		open.delete(child);
		child.stderr.emit("data", error);
		child.emit("close", 1);
	};
	/** Makes every later read fail with `message`, and every open stream too. */
	const failWith = (message: string) => {
		failure = message;
		for (const child of open) end(child, message);
	};
	beforeEach(() => {
		[streams, waiting] = [0, undefined];
		open.clear();
		// fakeRunner in ../fakes/runner.ts does not fit: it fails a stream only with its fixed 404 message, and only on poke().
		// Stands in for `fai-prompts watch`: a read or a stream prints the PR's line, or fails with the `failure` set when it starts. A stream that reads stays open until `failWith` fails it.
		runner.execFile = ((command: string, args: string[], options: object) => (command === "fai-prompts" ? (failure ? Promise.reject(fail("", failure, 1)) : Promise.reject(fail(lines, "", 124))) : original.execFile(command, args, options))) as unknown as typeof runner.execFile;
		runner.spawn = ((_command: string, _args: string[]) => {
			const stdin = { on() {}, end: () => open.delete(child) && child.emit("close", 0), write: (text: string) => { for (const op of text.split("\n").filter(Boolean).map((line) => JSON.parse(line))) if (op.op === "add") { lastId = op.id; setImmediate(() => open.has(child) && child.stdout.emit("data", lines.replace(/^\{/, `{"id":"${op.id}",`))); } } };
			const child = Object.assign(new EventEmitter(), { unref() {}, stdin, stdout: Object.assign(new EventEmitter(), { unref() {}, setEncoding() { return this; } }), stderr: Object.assign(new EventEmitter(), { setEncoding() { return this; } }) });
			streams += 1;
			if (waiting && streams >= waiting.count) waiting.resolve();
			const error = failure;
			if (!error) open.add(child);
			else setImmediate(() => end(child, error));
			return child;
		}) as unknown as typeof runner.spawn;
	});
	afterEach(() => (Object.assign(runner, original), stopServe()));
	/** Runs `poke` until `count` streams have started in all, waiting for the next stream to start (or 50ms) between pokes. Fails once STREAM_DEADLINE_MS passes. */
	async function streamed(count: number, poke: () => Promise<unknown>) {
		const start = Date.now();
		while (streams < count) {
			if (Date.now() - start > STREAM_DEADLINE_MS) assert.fail("the watch did not restart");
			await poke();
			if (streams < count) await new Promise<void>((resolve) => { waiting = { count: streams + 1, resolve }; setTimeout(resolve, 50); });
		}
	}

	/** Waits on a PR that read once, makes every later read fail with `message`, and returns the work note after `reads` more reads. Four reads pass the three-miss limit, and the restart backoff stays under a second. */
	async function noteAfterFailures(message: string, reads: number, woken: string[] = [], recover = false, then = "") {
		failure = "";
		lines = `${JSON.stringify({ source: "gh-pr acme/widgets#5", condition: "timeout", fields: { state: "OPEN", merged: "false", conflicts: "false", ci: "pending", comments: "" } })}\n`;
		const { ext, ctx, work, lastWidget } = await load(2, tempDir("work-agent"), { sendMessage: (message: { content?: string }) => void woken.push(String(message.content)) });
		await work({ action: "add", key: "a", text: "fix a", ref: "https://github.com/acme/widgets/pull/5" });
		await work({ action: "wait", key: "a", on: "pr" });
		failWith(message);
		const poke = async () => {
			await ext.fire("session_start", { reason: "reload" }, ctx);
			await ext.fire("before_agent_start", { prompt: "hi" }, ctx);
		};
		await streamed(streams + reads, poke);
		if (then) {
			failWith(then);
			await streamed(streams + 2, poke);
		}
		if (recover) {
			const failing = ext.module.workNote(ctx) as string;
			const failingWidget = lastWidget(200);
			failure = "";
			await streamed(streams + 1, () => ext.fire("before_agent_start", { prompt: "hi" }, ctx));
			await new Promise((resolve) => setImmediate(resolve));
			await ext.fire("before_agent_start", { prompt: "hi" }, ctx);
			woken.push(`NOTE ${failing}`, `WIDGET ${failingWidget}`);
		}
		return ext.module.workNote(ctx) as string;
	}

	test("reads that fail with a rate limit or a network error leave the ask unflagged", async () => {
		assert.doesNotMatch(await noteAfterFailures("watch: GitHub request failed for acme/widgets#5 (HTTP 403).\n", 4), /stale|could not be read/);
		assert.doesNotMatch(await noteAfterFailures("watch: GitHub request failed for acme/widgets#5.\n", 4), /stale|could not be read/);
	});

	test("three reads that find the PR missing flag the ask as unreadable", async () => {
		assert.match(await noteAfterFailures("watch: GitHub request failed for acme/widgets#5 (HTTP 404).\n", 4), /acme\/widgets#5 could not be read 3 times in a row/);
	});

	test("error events serve keeps retrying leave the ask unflagged", async () => {
		failure = "";
		lines = `${JSON.stringify({ source: "gh-pr acme/widgets#5", condition: "timeout", fields: { state: "OPEN", merged: "false", conflicts: "false", ci: "pending", comments: "" } })}\n`;
		const { ext, ctx, work } = await load(2, tempDir("work-agent"), { sendMessage() {} });
		await work({ action: "add", key: "a", text: "fix a", ref: "https://github.com/acme/widgets/pull/5" });
		await work({ action: "wait", key: "a", on: "pr" });
		const error = `${JSON.stringify({ id: lastId, error: "watch: GitHub request failed for acme/widgets#5 (HTTP 404)." })}\n`;
		for (let i = 0; i < 5; i++) for (const child of open) child.stdout.emit("data", error);
		await ext.fire("before_agent_start", { prompt: "hi" }, ctx);
		assert.doesNotMatch(ext.module.workNote(ctx) as string, /could not be read|stale/);
	});

	test("a rejected token shows in the work note, wakes the lead and clears on a good read", async () => {
		const woken: string[] = [];
		const note = await noteAfterFailures("watch: GitHub token rejected: HTTP 401 Bad credentials for acme/widgets#5.\n", 2, woken, true);
		assert.ok(woken.some((text) => /GitHub token rejected: HTTP 401 Bad credentials/.test(text) && !text.startsWith("NOTE")), "the lead was not woken");
		assert.match(woken.find((text) => text.startsWith("NOTE")) ?? "", /GitHub token rejected: HTTP 401 Bad credentials/);
		assert.doesNotMatch(note, /token rejected/);
		assert.match(woken.find((text) => text.startsWith("WIDGET")) ?? "", /token rejected/);
	});

	test("reads that a rejected token fails mark no link as missed", async () => {
		assert.doesNotMatch(await noteAfterFailures("watch: GitHub token rejected: HTTP 401 Bad credentials.\n", 4), /could not be read/);
	});

	test("a read that finds nothing after a rejected token keeps the warning", async () => {
		const note = await noteAfterFailures("watch: GitHub token rejected: HTTP 401 Bad credentials.\n", 2, [], false, "watch: GitHub request failed for acme/widgets#5 (HTTP 404).\n");
		assert.match(note, /GitHub token rejected/);
	});

	test("a failed read that is not a token rejection shows no warning", async () => {
		assert.doesNotMatch(await noteAfterFailures("watch: GitHub request failed for acme/widgets#5 (HTTP 403).\n", 2), /token rejected/);
	});

	test("work link fails on a token the gh call rejects, removes the link, shows the warning and clears it on a good read", async () => {
		const woken: string[] = [];
		const { work, ctx, ext } = await load(2, tempDir("work-agent"), { sendMessage: (message: { content?: string }) => void woken.push(String(message.content)) });
		await work({ action: "add", key: "a", text: "fix a" });
		fs.writeFileSync(ghFailure, "gh: Bad credentials (HTTP 401)\n");
		try {
			await assert.rejects(work({ action: "link", key: "a", ref: "o/r#7", kind: "pr" }), /GitHub token rejected: gh: Bad credentials \(HTTP 401\)/);
			assert.doesNotMatch(String(await work({ action: "list" })), /o\/r#7/);
			assert.ok(woken.some((text) => /GitHub token rejected: gh: Bad credentials/.test(text)), "the lead was not woken");
			assert.match(ext.module.workNote(ctx), /GitHub token rejected: gh: Bad credentials/);
		} finally {
			fs.rmSync(ghFailure);
		}
		await work({ action: "link", key: "a", ref: "o/r#8", kind: "pr" });
		assert.doesNotMatch(ext.module.workNote(ctx), /token rejected/);
	});

	test("work link of a linked ref on a rejected token keeps the link and does not say it was not saved", async () => {
		const woken: string[] = [];
		const { work, ctx, ext } = await load(2, tempDir("work-agent"), { sendMessage: (message: { content?: string }) => void woken.push(String(message.content)) });
		await work({ action: "add", key: "a", text: "fix a" });
		await work({ action: "link", key: "a", ref: "o/r#7", kind: "pr" });
		fs.writeFileSync(ghFailure, "gh: Bad credentials (HTTP 401)\n");
		try {
			await assert.rejects(work({ action: "link", key: "a", ref: "o/r#7", kind: "pr" }), (error: Error) => /GitHub token rejected/.test(error.message) && !/not saved/.test(error.message));
			assert.match(String(await work({ action: "list" })), /o\/r#7/);
			assert.match(ext.module.workNote(ctx), /GitHub token rejected/);
			assert.ok(woken.some((text) => /GitHub token rejected/.test(text)), "the lead was not woken");
		} finally {
			fs.rmSync(ghFailure);
		}
	});

	test("work link that gets a 401 while resolving the kind shows the warning and wakes once", async () => {
		const woken: string[] = [];
		const { work, ctx, ext } = await load(2, tempDir("work-agent"), { sendMessage: (message: { content?: string }) => void woken.push(String(message.content)) });
		await work({ action: "add", key: "a", text: "fix a" });
		fs.writeFileSync(ghFailure, "gh: Bad credentials (HTTP 401)\n");
		try {
			await assert.rejects(work({ action: "link", key: "a", ref: "o/r#7" }), /Bad credentials/);
			assert.match(ext.module.workNote(ctx), /GitHub token rejected/);
			assert.equal(woken.filter((text) => /GitHub token rejected/.test(text)).length, 1);
		} finally {
			fs.rmSync(ghFailure);
		}
	});
});
