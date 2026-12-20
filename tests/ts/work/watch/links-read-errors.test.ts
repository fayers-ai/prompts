import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { describe, test } from "vitest";
import { tempDir, useEnv } from "../../helpers.ts";
import { load } from "../helpers.ts";

describe("work link read failures", () => {
	const bin = tempDir("work-read-errors-bin");
	const lines = path.join(bin, "lines.jsonl");
	const failure = path.join(bin, "failure");
	const args = path.join(bin, "args.log");
	fs.writeFileSync(path.join(bin, "fai-prompts"), `#!/bin/sh\necho "$@" >> ${args}\ncase "$*" in *--interval*) sleep 0.2; [ -f ${failure} ] && { cat ${failure} >&2; exit 1; }; cat ${lines}; sleep 30; exit 0;; esac\n[ -f ${failure} ] && { cat ${failure} >&2; exit 1; }\ncat ${lines}\nexit 124\n`, { mode: 0o755 });
	const ghFailure = path.join(bin, "gh-failure");
	fs.writeFileSync(path.join(bin, "gh"), `#!/bin/sh\n[ -f ${ghFailure} ] && { cat ${ghFailure} >&2; exit 1; }\necho ok\n`, { mode: 0o755 });
	useEnv(() => ({ PI_CONTEXT_CHILD: undefined, PI_CONTEXT_STREAM_RETRY_MS: "50", PATH: `${bin}${path.delimiter}${process.env.PATH}` }));

	/** Waits on a PR that read once, makes every later read fail with `message`, and returns the work note after `reads` more reads. Four reads pass the three-miss limit, and the restart backoff stays under a second. */
	async function noteAfterFailures(message: string, reads: number, woken: string[] = [], recover = false, then = "") {
		fs.rmSync(failure, { force: true });
		fs.writeFileSync(lines, `${JSON.stringify({ source: "gh-pr acme/widgets#5", condition: "timeout", fields: { state: "OPEN", merged: "false", conflicts: "false", ci: "pending", comments: "" } })}\n`);
		const { ext, ctx, work, lastWidget } = await load(2, tempDir("work-agent"), { sendMessage: (message: { content?: string }) => void woken.push(String(message.content)) });
		await work({ action: "add", key: "a", text: "fix a", ref: "https://github.com/acme/widgets/pull/5" });
		await work({ action: "wait", key: "a", on: "pr" });
		fs.writeFileSync(failure, message);
		const reading = () => fs.readFileSync(args, "utf8").split("\n").filter((line) => line.includes("--interval")).length;
		const start = reading();
		const deadline = Date.now() + 15_000;
		while (reading() < start + reads && Date.now() < deadline) {
			await ext.fire("session_start", { reason: "reload" }, ctx);
			await ext.fire("before_agent_start", { prompt: "hi" }, ctx);
			await new Promise((resolve) => setTimeout(resolve, 50));
		}
		assert.ok(reading() >= start + reads, "the watch did not restart");
		if (then) {
			fs.writeFileSync(failure, then);
			const next = reading();
			while (reading() < next + 2 && Date.now() < deadline + 15_000) await new Promise((resolve) => setTimeout(resolve, 50));
		}
		if (recover) {
			const failing = ext.module.workNote(ctx) as string;
			const failingWidget = lastWidget(200);
			fs.rmSync(failure, { force: true });
			const good = reading();
			while (reading() < good + 2 && Date.now() < deadline + 15_000) {
				await ext.fire("before_agent_start", { prompt: "hi" }, ctx);
				await new Promise((resolve) => setTimeout(resolve, 50));
			}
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
