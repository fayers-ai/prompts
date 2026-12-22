import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { describe, test, vi } from "vitest";
import { applyStates, pinnedFor, type Link, LINK_SOURCES_CHANNEL, linkBadge, linkMarkdown, linkReason, linkUrl, parseLink } from "../../../src/llm_prompts/prompts/pi/extensions/pi-context/work/links.ts";
import { scheduleLinkReads } from "../../../src/llm_prompts/prompts/pi/extensions/pi-context/work/link/schedule.ts";
import { forksAgentDir, tempDir, useEnv, waitForEntry } from "../helpers.ts";
import { load, storedFile } from "./helpers.ts";

describe("work link wakes", () => {
	const bin = tempDir("work-links-bin");
	const lines = path.join(bin, "lines.jsonl");
	const args = path.join(bin, "args.log");
	/** `fai-prompts watch serve`: logs each add op, prints the lines of its refs at once and again each time they change, tagged with the op's id. */
	const serve = path.join(bin, "serve.js");
	fs.writeFileSync(serve, `const fs = require("fs");
const watched = new Map();
require("readline").createInterface({ input: process.stdin }).on("line", (line) => {
	const op = JSON.parse(line);
	if (op.op === "remove") return watched.delete(op.id);
	fs.appendFileSync(${JSON.stringify(args)}, op.source + " " + op.args.join(" ") + "\\n");
	watched.set(op.id, null);
});
setInterval(() => {
	const cur = fs.readFileSync(${JSON.stringify(lines)}, "utf8").trim();
	for (const [id, prev] of watched) if (cur !== prev) { watched.set(id, cur); console.log(cur.replace(/^\\{/gm, '{"id":"' + id + '",')); }
}, 50);
process.stdin.on("end", () => process.exit(0));
`);
	fs.writeFileSync(path.join(bin, "fai-prompts"), `#!/bin/sh\necho "$@" >> ${args}\ncase "$1 $2" in "watch serve") exec node ${serve};; esac\ncat ${lines}\nexit 124\n`, { mode: 0o755 });
	fs.writeFileSync(path.join(bin, "gh"), "#!/bin/sh\necho ok\n", { mode: 0o755 });
	useEnv(() => ({ PI_CONTEXT_CHILD: undefined, PATH: `${bin}${path.delimiter}${process.env.PATH}` }));
	const report = (source: string, fields: object) => fs.writeFileSync(lines, `${JSON.stringify({ source, condition: "timeout", fields })}\n`);
	const prFields = (fields: object) => ({ state: "OPEN", merged: "false", conflicts: "false", ci: "pending", comments: "", ...fields });
	const pr = (fields: object) => report("gh-pr acme/widgets#5", prFields(fields));
	const issue = (fields: object) => report("gh-issue acme/widgets#3", { state: "OPEN", closed: "false", comments: "", prs: "", ...fields });

	test("wait on pr links the PR ref of a finished fork on the ask and names the link command when none is linked", async () => {
		const registry = Symbol.for("pi-context.registry");
		const runs = [{ name: "w", state: "done", task: "", work: "a", endedAt: 1, replyRef: "https://github.com/acme/widgets/pull/5" }];
		(globalThis as any)[registry] = { all: () => runs, live: () => [] };
		try {
			const { work } = await load();
			pr({});
			await work({ action: "add", key: "a", text: "fix a" });
			await work({ action: "add", key: "b", text: "fix b" });
			assert.match(await work({ action: "wait", key: "a", on: "pr" }), /^waiting on CI, review or merge: a\./);
			await assert.rejects(work({ action: "wait", key: "b", on: "pr" }), /`work link b <ref>`, then `work wait b on pr`/);
		} finally {
			delete (globalThis as any)[registry];
		}
	});

	async function lead(pi: object = {}) {
		const sent: any[] = [];
		const loaded = await load(2, tempDir("work-agent"), { sendMessage: (...args: unknown[]) => sent.push(args), ...pi });
		const { ext, ctx } = loaded;
		const wakes = async (count: number) => {
			await ext.fire("session_start", { reason: "reload" }, ctx);
			await ext.fire("before_agent_start", { prompt: "hi" }, ctx);
			await waitForEntry(() => [sent.length], (length) => length === count, 5000);
			return sent.at(-1);
		};
		return { ...loaded, sent, wakes };
	}

	test("wait on pr sees a link made in the same concurrent batch", async () => {
		const { work } = await lead();
		pr({});
		await work({ action: "add", key: "a", text: "fix a" });
		const results = await Promise.allSettled([work({ action: "link", key: "a", ref: "https://github.com/acme/widgets/pull/5" }), work({ action: "wait", key: "a", on: "pr" })]);
		assert.deepEqual(results.map((result) => result.status), ["fulfilled", "fulfilled"]);
	});

	test("wait on pr keeps the link states read for other asks", async () => {
		const { work } = await lead();
		const line = (n: number) => JSON.stringify({ source: `gh-pr acme/widgets#${n}`, condition: "timeout", fields: prFields({}) });
		fs.writeFileSync(lines, "");
		await work({ action: "add", key: "a", text: "fix a", ref: "https://github.com/acme/widgets/pull/5" });
		await work({ action: "add", key: "b", text: "fix b" });
		await work({ action: "link", key: "b", ref: "https://github.com/acme/widgets/pull/6" });
		fs.writeFileSync(lines, `${line(5)}\n${line(6)}\n`);
		await work({ action: "wait", key: "a", on: "pr" });
		assert.match((await work({ action: "list" })) as string, /\[acme\/widgets#6\]\([^)]*\) ci-pending/);
	});

	test("a PR in any repo wakes the lead once when its CI fails, and again once it leaves the merge queue", async () => {
		const { work, wakes } = await lead();
		pr({});
		await work({ action: "add", key: "a", text: "fix a", ref: "https://github.com/acme/widgets/pull/5" });
		pr({ ci: "fail" });
		const [message, options] = await wakes(1);
		assert.deepEqual(options, { deliverAs: "steer", triggerTurn: true });
		assert.match(message.content, /a: acme\/widgets#5 failed CI/);
		assert.equal(message.display, true);
		pr({ ci: "fail", dequeued: "true" });
		const [dequeued] = await wakes(2);
		assert.match(dequeued.content, /a: acme\/widgets#5 left the merge queue: fix the cause and mark it ready again/);
		assert.doesNotMatch(dequeued.content, /failed CI|is blocked/);
	});

	test("a PR queued with failed merge-queue checks wakes the lead with the fix", async () => {
		const { work, wakes } = await lead();
		pr({});
		await work({ action: "add", key: "a", text: "fix a", ref: "https://github.com/acme/widgets/pull/5" });
		pr({ queue_failed: "true" });
		const [failed] = await wakes(1);
		assert.match(failed.content, /a: acme\/widgets#5 failed its merge-queue checks: fix the cause and mark it ready again/);
	});

	test("a PR with no progress for a day wakes the lead to resume its owner", async () => {
		const { work, wakes } = await lead();
		pr({});
		await work({ action: "add", key: "a", text: "fix a", ref: "https://github.com/acme/widgets/pull/5" });
		pr({ idle: "true" });
		const [idle] = await wakes(1);
		assert.match(idle.content, /a: acme\/widgets#5 has made no progress: resume its owner/);
	});

	test("a dequeued PR in a repo that has a contribute command gets the ready command with its repo and number", async () => {
		const { work, wakes, agentDir } = await lead();
		fs.writeFileSync(path.join(agentDir, "pi-context", "forks.json"), JSON.stringify({ maxWork: 2, contribute: { repos: ["acme/widgets"], ready: "acme ready --repo {repo} --tier <tier> {number}" } }));
		pr({});
		await work({ action: "add", key: "a", text: "fix a", ref: "https://github.com/acme/widgets/pull/5" });
		pr({ dequeued: "true" });
		const [dequeued] = await wakes(1);
		assert.match(dequeued.content, /a: acme\/widgets#5 left the merge queue: fix the cause, then run `acme ready --repo acme\/widgets --tier <tier> 5`/);
		assert.doesNotMatch(dequeued.content, /gh |fai/);
	});

	for (const [waits, fields] of [
		["a review GitHub requires", { review_required: "true" }],
		["the approval label", { review_required: "false", labels: "pending:approval,tests" }],
	] as const)
	test(`a PR waiting on ${waits} wakes the lead to pin an ask, and its waiting ask shows as approval, also while it waits on the user`, async () => {
		const { work, wakes, pin, ext, ctx, sent } = await lead();
		pr({ ci: "pass", head: "4e4f59e0123", review_required: "false" });
		await work({ action: "add", key: "a", text: "fix a", ref: "https://github.com/acme/widgets/pull/5" });
		pr({ ci: "pass", head: "4e4f59e0123", ...fields });
		await ext.fire("session_start", { reason: "reload" }, ctx);
		await ext.fire("before_agent_start", { prompt: "hi" }, ctx);
		while (!/ approval$/m.test((await work({ action: "list" })) as string)) await new Promise((resolve) => setTimeout(resolve, 20));
		assert.equal(sent.length, 0);
		pr({ ci: "pass", head: "4e4f59e0123", ...fields, again: "1" });
		const [message] = await wakes(1);
		assert.match(message.content, /a: acme\/widgets#5 waits on the user's approval at head 4e4f59e: pin an ask for it/);
		assert.match(await work({ action: "wait", key: "a", on: "pr" }), /^waiting on the user's approval: a\./);
		assert.match((await work({ action: "list" })) as string, /^approval a: fix a\n {2}\[acme\/widgets#5\]\([^)]*\) approval$/);
		pin();
		assert.match(await work({ action: "wait", key: "a" }), /^waiting on the user's approval: a\./);
		assert.match((await work({ action: "list" })) as string, /^approval a: fix a\n {2}\[acme\/widgets#5\]\([^)]*\) approval$/);
	});

	test("a PR blocked on checks does not show its ask as waiting on the user's approval", async () => {
		const { work, ext, ctx } = await lead();
		pr({ ci: "pass", head: "4e4f59e0123", review_required: "false" });
		await work({ action: "add", key: "a", text: "fix a", ref: "https://github.com/acme/widgets/pull/5" });
		pr({ ci: "pending", head: "4e4f59e0123", review_required: "true", labels: "tests,blocked:checks,review:agent" });
		await ext.fire("session_start", { reason: "reload" }, ctx);
		await ext.fire("before_agent_start", { prompt: "hi" }, ctx);
		await new Promise((resolve) => setTimeout(resolve, 200));
		assert.doesNotMatch(await work({ action: "wait", key: "a", on: "pr" }), /user's approval/);
	});

	test("a PR merge conflict wakes the lead to rebase it, not as blocked", async () => {
		const { work, wakes } = await lead();
		pr({});
		await work({ action: "add", key: "a", text: "fix a", ref: "https://github.com/acme/widgets/pull/5" });
		pr({ conflicts: "true" });
		const [message] = await wakes(1);
		assert.match(message.content, /a: acme\/widgets#5 has a merge conflict: rebase it onto its base and push/);
		assert.doesNotMatch(message.content, /is blocked/);
	});

	test("an issue wakes the lead on a new comment, a PR that fixes it and its close", async () => {
		const { work, wakes } = await lead();
		issue({});
		await work({ action: "add", key: "a", text: "fix a", ref: "https://github.com/acme/widgets/issues/3" });
		issue({ comments: "11" });
		assert.match((await wakes(1))[0].content, /a: acme\/widgets#3 has new comments/);
		issue({ comments: "11", prs: "acme/widgets#9" });
		assert.match((await wakes(2))[0].content, /a: acme\/widgets#3 has fixing PR acme\/widgets#9/);
		issue({ comments: "11", prs: "acme/widgets#9", state: "CLOSED", closed: "true" });
		assert.match((await wakes(3))[0].content, /a: acme\/widgets#3 closed/);
	});

	test("a link source streams updates without another read", async () => {
		let send: ((ref: string, fields: Record<string, string>) => void) | undefined;
		let reads = 0;
		const review = { kind: "review", change: true, match: (ref: string) => ref === "REVIEW-42" ? ref : undefined, read: async (refs: string[]) => { reads++; return new Map(refs.map((ref) => [ref, { status: "open" }])); }, stream: (_refs: string[], onFields: typeof send) => { send = onFields; }, state: (fields: Record<string, string>) => fields.status, events: (fields: Record<string, string>) => fields.status === "merged" ? ["merged"] : [] };
		const events = { on: () => () => {}, emit: (channel: string, data: { reply: (source: object) => void }) => channel === LINK_SOURCES_CHANNEL && data.reply(review) };
		const { work } = await lead({ events });
		await work({ action: "add", key: "a", text: "fix a", ref: "REVIEW-42" });
		assert.ok(send);
		const before = reads;
		send("REVIEW-42", { status: "merged" });
		assert.equal(await work({ action: "list" }), "no asks");
		assert.equal(reads, before);
	});

	test("link sources read again at their own intervals", async () => {
		const reads: Record<string, number> = { fast: 0, slow: 0 };
		const source = (kind: string, interval: number) => ({ kind, interval, match: (ref: string) => ref === kind ? ref : undefined, read: async (refs: string[]) => { reads[kind]++; return new Map(refs.map((ref) => [ref, {}])); }, state: () => "open", events: () => ["open"] });
		const sources = [source("fast", 100), source("slow", 10_000)];
		const events = { on: () => () => {}, emit: (channel: string, data: { reply: (source: object) => void }) => { if (channel === LINK_SOURCES_CHANNEL) sources.forEach(data.reply); } };
		const { work, ext, ctx } = await lead({ events });
		await work({ action: "add", key: "a", text: "fix a", ref: "fast" });
		await work({ action: "add", key: "b", text: "fix b", ref: "slow" });
		const initial = { ...reads };
		await ext.fire("session_start", { reason: "reload" }, ctx);
		try {
			await waitForEntry(() => [reads.slow], (count) => count > initial.slow, 2000);
			const before = { ...reads };
			await waitForEntry(() => [reads.fast], (count) => count > before.fast, 2000);
			assert.equal(reads.slow, before.slow);
		} finally {
			await ext.fire("session_shutdown", {}, ctx);
		}
	});

	test("linking another ref does not delay a source's scheduled read", async () => {
		let reads = 0;
		const source = { kind: "review", interval: 1000, match: (ref: string) => ref.startsWith("REVIEW-") ? ref : undefined, read: async (refs: string[]) => { reads++; return new Map(refs.map((ref) => [ref, {}])); }, state: () => "open", events: () => ["open"] };
		const events = { on: () => () => {}, emit: (channel: string, data: { reply: (source: object) => void }) => { if (channel === LINK_SOURCES_CHANNEL) data.reply(source); } };
		const { work, ext, ctx } = await lead({ events });
		vi.useFakeTimers();
		try {
			await work({ action: "add", key: "a", text: "fix a", ref: "REVIEW-1" });
			await ext.fire("session_start", { reason: "reload" }, ctx);
			await vi.advanceTimersByTimeAsync(1);
			await vi.advanceTimersByTimeAsync(500);
			await work({ action: "add", key: "b", text: "fix b", ref: "REVIEW-2" });
			const before = reads;
			await vi.advanceTimersByTimeAsync(500);
			assert.equal(reads, before + 1);
		} finally {
			await ext.fire("session_shutdown", {}, ctx);
			vi.useRealTimers();
		}
	});

	test("a long polling interval does not trigger an immediate read", async () => {
		const source = { kind: "long", interval: 2 ** 31 + 1000, match: (ref: string) => ref === "long" ? ref : undefined, read: async () => new Map(), state: () => "open", events: () => ["open"] };
		const events = { on: () => () => {}, emit: (channel: string, data: { reply: (source: object) => void }) => { if (channel === LINK_SOURCES_CHANNEL) data.reply(source); } };
		await lead({ events });
		vi.useFakeTimers();
		try {
			const read = vi.fn();
			scheduleLinkReads([{ kind: "long", ref: "long" }], new Map([["long", Date.now()]]), read);
			await vi.advanceTimersByTimeAsync(1);
			assert.equal(read.mock.calls.length, 0);
		} finally {
			vi.useRealTimers();
		}
	});

	test("a link source another extension gives tracks its refs and ends an ask waiting on them", async () => {
		let status = "open";
		const review = { kind: "review", change: true, match: (ref: string) => (/^REVIEW-\d+$/.test(ref) ? ref : undefined), read: async (refs: string[]) => new Map(refs.map((ref) => [ref, { status }])), state: (fields: { status: string }) => fields.status, events: (fields: { status: string }) => (fields.status === "merged" ? ["merged"] : []) };
		const events = { on: () => () => {}, emit: (channel: string, data: { reply: (source: object) => void }) => channel === LINK_SOURCES_CHANNEL && data.reply(review) };
		const { work, wakes } = await lead({ events });
		await work({ action: "add", key: "a", text: "fix a", ref: "REVIEW-42" });
		assert.match(await work({ action: "list" }), /REVIEW-42 open/);
		await work({ action: "wait", key: "a", on: "pr" });
		status = "merged";
		assert.match((await wakes(1))[0].content, /work: done a, its PRs merged/);
	});

	test("a link source's review findings wake the lead and flag its waiting ask stale", async () => {
		let findings: string[] = [];
		const review = { kind: "review", change: true, match: (ref: string) => (/^REVIEW-\d+$/.test(ref) ? ref : undefined), read: async (refs: string[]) => new Map(refs.map((ref) => [ref, {}])), state: () => "open", events: () => ["open", ...findings] };
		const events = { on: () => () => {}, emit: (channel: string, data: { reply: (source: object) => void }) => channel === LINK_SOURCES_CHANNEL && data.reply(review) };
		const { work, wakes } = await lead({ events });
		await work({ action: "add", key: "a", text: "fix a", ref: "REVIEW-42" });
		await work({ action: "wait", key: "a", on: "pr" });
		findings = ["findings 2"];
		assert.match((await wakes(1))[0].content, /a: REVIEW-42 has unresolved review findings[^]*a \(its PR has unresolved review findings/);
	});

	test("a link source's ready event wakes the lead", async () => {
		let ready: string[] = [];
		const review = { kind: "review", change: true, match: (ref: string) => (/^REVIEW-\d+$/.test(ref) ? ref : undefined), read: async (refs: string[]) => new Map(refs.map((ref) => [ref, {}])), state: () => "open", events: () => ["open", ...ready] };
		const events = { on: () => () => {}, emit: (channel: string, data: { reply: (source: object) => void }) => channel === LINK_SOURCES_CHANNEL && data.reply(review) };
		const { work, wakes } = await lead({ events });
		await work({ action: "add", key: "a", text: "fix a", ref: "REVIEW-42" });
		await work({ action: "wait", key: "a", on: "pr" });
		ready = ["ready"];
		assert.match((await wakes(1))[0].content, /a: REVIEW-42 is ready for review/);
	});

	test("a link source whose whole read fails counts no misses on its links", async () => {
		let reads = 0;
		const review = { kind: "review", change: true, match: (ref: string) => (/^REVIEW-\d+$/.test(ref) ? ref : undefined), read: async (refs: string[]) => {
			if (reads++) throw new Error("offline");
			return new Map(refs.map((ref) => [ref, {}]));
		}, state: () => "open", events: () => ["open"] };
		const events = { on: () => () => {}, emit: (channel: string, data: { reply: (source: object) => void }) => channel === LINK_SOURCES_CHANNEL && data.reply(review) };
		const { ext, ctx, sent, work } = await lead({ events });
		await work({ action: "add", key: "a", text: "fix a", ref: "REVIEW-42" });
		await work({ action: "wait", key: "a", on: "pr" });
		const deadline = Date.now() + 10_000;
		while (reads < 6 && Date.now() < deadline) {
			await ext.fire("session_start", { reason: "reload" }, ctx);
			await ext.fire("before_agent_start", { prompt: "hi" }, ctx);
			await new Promise((resolve) => setTimeout(resolve, 50));
		}
		assert.ok(reads >= 6);
		assert.deepEqual(sent, []);
		assert.doesNotMatch(ext.module.workNote(ctx), /stale/);
	});

	test("a PR read again counts merge queue removals since the last read", async () => {
		const { work, wakes } = await lead();
		pr({});
		fs.writeFileSync(args, "");
		await work({ action: "add", key: "a", text: "fix a", ref: "https://github.com/acme/widgets/pull/5" });
		pr({ dequeued: "true" });
		await wakes(1);
		const [first, second] = fs.readFileSync(args, "utf8").trim().split("\n").filter((line) => /^(watch )?gh-pr /.test(line));
		assert.doesNotMatch(first, /--since/);
		assert.match(second, /--since \d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ/);
	});

	test("a long-lived watch streams a PR's changes to the lead with no new turn", async () => {
		const { ext, ctx, work, sent } = await lead();
		pr({});
		await work({ action: "add", key: "a", text: "fix a", ref: "https://github.com/acme/widgets/pull/5" });
		await work({ action: "wait", key: "a", on: "pr" });
		await ext.fire("session_start", { reason: "reload" }, ctx);
		pr({ conflicts: "true" });
		const [[message, options]] = await waitForEntry(() => [sent], (entries) => entries.length > 0, 5000);
		assert.match(message.content, /a: acme\/widgets#5 has a merge conflict/);
		assert.equal(options.triggerTurn, true);
		assert.equal(message.display, true);
		assert.match(fs.readFileSync(args, "utf8"), /^gh-pr acme\/widgets#5 --until changed:state .*--until state=OPEN/m);
	});

	test("a stream started again shows a change made while no stream ran", async () => {
		const { ext, ctx, work, wakes, agentDir } = await lead();
		pr({});
		await work({ action: "add", key: "a", text: "fix a", ref: "https://github.com/acme/widgets/pull/5" });
		await work({ action: "wait", key: "a", on: "pr" });
		await ext.fire("session_start", { reason: "reload" }, ctx);
		pr({ conflicts: "true" });
		assert.match((await wakes(1))[0].content, /a: acme\/widgets#5 has a merge conflict/);
		await ext.fire("session_shutdown", {}, ctx);
		pr({});
		await ext.fire("session_start", { reason: "reload" }, ctx);
		await waitForEntry(() => [fs.readFileSync(storedFile(agentDir, "s1"), "utf8")], (stored) => !stored.includes('"conflicts"'), 5000);
	});

	test("each PR merge of an ask wakes the lead, and the ask ends once its last PR merges", async () => {
		const { work, wakes } = await lead();
		const prs = (five: object, six: object) => fs.writeFileSync(lines, [["5", five], ["6", six]].map(([number, fields]) => `${JSON.stringify({ source: `gh-pr acme/widgets#${number}`, condition: "timeout", fields: prFields(fields as object) })}\n`).join(""));
		prs({}, {});
		await work({ action: "add", key: "a", text: "fix a", ref: "https://github.com/acme/widgets/pull/5" });
		await work({ action: "link", key: "a", ref: "https://github.com/acme/widgets/pull/6" });
		await work({ action: "wait", key: "a", on: "pr" });
		prs({ merged: "true", state: "CLOSED" }, {});
		assert.match((await wakes(1))[0].content, /a: acme\/widgets#5 merged/);
		prs({ merged: "true", state: "CLOSED" }, { merged: "true", state: "CLOSED" });
		const [last] = await wakes(2);
		assert.match(last.content, /a: acme\/widgets#6 merged/);
		assert.match(last.content, /work: done a, its PRs merged/);
	});

	test("a PR merged into a non-default branch wakes as merged, not closed", async () => {
		const { work, wakes } = await lead();
		pr({});
		await work({ action: "add", key: "a", text: "fix a", ref: "https://github.com/acme/widgets/pull/5" });
		await work({ action: "wait", key: "a", on: "pr" });
		pr({ merged: "false", merged_any: "true", state: "CLOSED" });
		const [wake] = await wakes(1);
		assert.match(wake.content, /a: acme\/widgets#5 merged/);
		assert.doesNotMatch(wake.content, /closed/);
	});

	/** A registry holding one live fork `a` that staffs ask `a`, and ends it with a ref, as the fork extension does. */
	function fork() {
		const listeners: ((run: object) => void)[] = [];
		const run: { name: string; work: string; task: string; endedAt?: number; ref?: string } = { name: "a", work: "a", task: "" };
		(globalThis as any)[Symbol.for("pi-context.registry")] = { all: () => [run], live: () => (run.endedAt ? [] : [run]), onChange: (listener: (run: object) => void) => (listeners.push(listener), () => {}) };
		return (ref?: string) => {
			Object.assign(run, { endedAt: Date.now(), replyRef: ref });
			for (const listener of listeners) listener(run);
		};
	}

	test("a doing ask whose fork ended on a PR out of draft with CI not awaiting approval waits on that PR unflagged, else stays doing", async () => {
		try {
			for (const [fields, status] of [[{}, "waiting"], [{ draft: "true" }, "doing"], [{ ci: "approval" }, "doing"]] as const) {
				const end = fork();
				const { ext, work, ctx } = await lead();
				pr(fields);
				await work({ action: "add", key: "a", text: "fix a" });
				await ext.fire("session_start", { reason: "startup" }, ctx);
				end("https://github.com/acme/widgets/pull/5");
				assert.doesNotMatch(ext.module.workNote(ctx), /stale/);
				await waitForEntry(() => ext.module.sessionWork(ctx)[0].links ?? [], (link) => link.events !== undefined, 5000);
				assert.equal(ext.module.sessionWork(ctx)[0].status, status, JSON.stringify(fields));
			}
		} finally {
			delete (globalThis as any)[Symbol.for("pi-context.registry")];
		}
	});

	test("a fork that ends on a PR whose read shows no state wakes the lead", async () => {
		try {
			const end = fork();
			const { ext, work, ctx, sent } = await lead();
			fs.writeFileSync(lines, "");
			await work({ action: "add", key: "a", text: "fix a" });
			await ext.fire("session_start", { reason: "startup" }, ctx);
			end("https://github.com/acme/widgets/pull/5");
			const [message, options] = await waitForEntry(() => sent, ([message]) => /acme\/widgets#5/.test(message.content), 5000);
			assert.match(message.content, /^work: a: could not read \[acme\/widgets#5\]\([^)]*\)\.$/);
			assert.deepEqual(options, { deliverAs: "steer", triggerTurn: true });
		} finally {
			delete (globalThis as any)[Symbol.for("pi-context.registry")];
		}
	});

	test("a doing ask whose PRs merged before its fork ended ends when the fork ends", async () => {
		try {
			const end = fork();
			const { ext, work, ctx } = await lead();
			pr({ merged: "true", state: "CLOSED" });
			await work({ action: "add", key: "a", text: "fix a", ref: "https://github.com/acme/widgets/pull/5" });
			await ext.fire("session_start", { reason: "startup" }, ctx);
			assert.equal(ext.module.sessionWork(ctx)[0].status, "doing");
			end();
			assert.equal(ext.module.sessionWork(ctx)[0].status, "done");
		} finally {
			delete (globalThis as any)[Symbol.for("pi-context.registry")];
		}
	});

	test("a doing ask whose PR got comments since its first read stays doing when its fork ends", async () => {
		try {
			const end = fork();
			const { ext, work, ctx, wakes } = await lead();
			pr({});
			await work({ action: "add", key: "a", text: "fix a", ref: "https://github.com/acme/widgets/pull/5" });
			pr({ comments: "i1" });
			await wakes(1);
			end();
			assert.equal(ext.module.sessionWork(ctx)[0].status, "doing");
		} finally {
			delete (globalThis as any)[Symbol.for("pi-context.registry")];
		}
	});
});

describe("work link stale reasons", () => {
	const waiting = (events: string[]) => linkReason({ status: "waiting", on: "pr", links: [{ ref: "acme/widgets#5", kind: "pr", events }], at: 0 }, false);

	test("a merge conflict or a merge-queue removal flags a waiting ask stale", () => {
		assert.equal(waiting(["open", "conflicts"]), "its PR has a merge conflict: rebase it onto its base and push");
		assert.equal(waiting(["open", "dequeued"]), "its PR left the merge queue: fix the cause and mark it ready again");
		assert.equal(waiting(["open"]), undefined);
	});

	test("a merged PR does not flag an ask that has another open PR or waits", () => {
		const merged = { ref: "acme/widgets#5", kind: "pr", events: ["merged"] };
		const open = { ref: "acme/widgets#6", kind: "pr", events: ["open"] };
		assert.equal(linkReason({ status: "doing", links: [merged, open] }, false), undefined);
		assert.equal(linkReason({ status: "waiting", links: [merged] }, false), undefined);
		assert.equal(linkReason({ status: "doing", links: [merged] }, false), "its PR merged");
		assert.equal(linkReason({ status: "waiting", on: "pr", links: [merged] }, false), "its PR merged");
	});

	test("a problem PR flags an ask in any state, and a green ready PR does not", () => {
		const reason = (status: string, staffed: boolean, events: string[], state?: string) => linkReason({ status, links: [{ ref: "acme/widgets#5", kind: "pr", events, state }] }, staffed);
		assert.match(reason("doing", true, ["open", "ci-failed"]) ?? "", /failed CI/);
		assert.match(reason("queued", false, ["open", "findings 2"]) ?? "", /unresolved review findings/);
		assert.match(reason("doing", false, ["open"], "draft") ?? "", /draft/);
		assert.equal(reason("doing", true, ["open"], "draft"), undefined);
		assert.match(reason("waiting", true, ["open"], "draft") ?? "", /draft/);
		assert.match(reason("doing", false, ["open", "blocked"]) ?? "", /is blocked/);
		assert.equal(reason("doing", true, ["open", "ready"], "ci-pass"), undefined);
		assert.equal(reason("done", false, ["open", "ci-failed"]), undefined);
	});

	test("a waiting ask whose owning fork is live, or that waited after the event, is not stale again", () => {
		const failed = { ref: "acme/widgets#5", kind: "pr", events: ["open", "ci-failed"], eventsAt: 1000 };
		const ask = (at: number, links: Link[] = [failed]) => linkReason({ status: "waiting", on: "pr", links, at }, false);
		assert.equal(ask(500), "its PR failed CI");
		assert.equal(ask(2000), undefined);
		assert.equal(linkReason({ status: "waiting", on: "pr", links: [failed], at: 500 }, true), undefined);
		assert.equal(ask(2000, [{ ...failed, events: ["open", "conflicts"], eventsAt: 3000 }]), "its PR has a merge conflict: rebase it onto its base and push");
	});

	test("a waited ask is judged by its PR links, not by a plain link or an issue", () => {
		const failed = { ref: "acme/widgets#5", kind: "pr", events: ["open", "ci-failed"], eventsAt: 1000 };
		const note: Link = { ref: "notes", kind: "link" };
		const issue: Link = { ref: "acme/widgets#6", kind: "issue", eventsAt: 3000 };
		const ask = (links: Link[]) => linkReason({ status: "waiting", on: "pr", links, at: 2000 }, false);
		assert.equal(ask([failed, note]), undefined);
		assert.equal(ask([failed, issue]), undefined);
		assert.equal(ask([{ ...failed, eventsAt: 3000 }, note]), "its PR failed CI");
	});

	test("applyStates stamps when a link's events change", () => {
		const link: Link = { ref: "acme/widgets#5", kind: "pr", events: ["open"], eventsAt: 1 };
		applyStates([link], new Map([["pr acme/widgets#5", { state: "open", events: ["open"], readAt: "2026-01-01T00:00:00Z" }]]));
		assert.equal(link.eventsAt, 1);
		applyStates([link], new Map([["pr acme/widgets#5", { state: "open", events: ["open", "ci-failed"], readAt: "2026-01-01T00:00:01Z" }]]));
		assert.ok((link.eventsAt ?? 0) > 1);
	});

	test("applyStates ignores a read older than the one the link holds", () => {
		const link: Link = { ref: "acme/widgets#5", kind: "pr" };
		const at = (state: string, readAt: string) => new Map([["pr acme/widgets#5", { state, events: [state], readAt }]]);
		applyStates([link], at("open", "2026-01-01T00:00:02Z"));
		applyStates([link], at("draft", "2026-01-01T00:00:01Z"));
		assert.equal(link.state, "open");
	});

	test("review findings cleared to zero neither wake the lead nor flag a waiting ask stale", () => {
		const link = { ref: "acme/widgets#5", kind: "pr", events: ["open", "findings 2"] };
		const { woke, urgent } = applyStates([link], new Map([["pr acme/widgets#5", { state: "open", events: ["open", "findings 0"], readAt: "2026-01-01T00:00:00Z" }]]));
		assert.deepEqual({ woke, urgent }, { woke: [], urgent: false });
		assert.equal(waiting(["open", "findings 0"]), undefined);
	});
});

describe("work link fixing PR wake", () => {
	const read = (prs: string) => new Map([["issue acme/widgets#3", { state: "open", events: ["open", ...(prs ? [`pr ${prs}`] : [])], readAt: "2026-01-01T00:00:00Z" }]]);

	test("a fixing PR wakes the lead unless the ask already links it", () => {
		const issue = { ref: "acme/widgets#3", kind: "issue", events: ["open"] };
		const pull = { ref: "Acme/Widgets#9", kind: "pr" };
		assert.deepEqual(applyStates([issue, pull], read("acme/widgets#9")).woke, []);
		assert.deepEqual(applyStates([{ ref: "acme/widgets#3", kind: "issue", events: ["open"] }, { ref: "acme/widgets#4", kind: "pr" }], read("acme/widgets#9")).woke, ["acme/widgets#3 has fixing PR acme/widgets#9"]);
	});
});

describe("work link fixing PR claimed by another ask", () => {
	test("a PR another ask links gives no fixing PR wake", () => {
		const read = new Map([["issue acme/widgets#3", { state: "open", events: ["open", "pr acme/widgets#9"], readAt: "2026-01-01T00:00:00Z" }]]);
		assert.deepEqual(applyStates([{ ref: "acme/widgets#3", kind: "issue", events: ["open"] }], read, [], [], ["pr acme/widgets#9"]).woke, []);
		assert.deepEqual(applyStates([{ ref: "acme/widgets#3", kind: "issue", events: ["open"] }], read, [], [], []).woke, ["acme/widgets#3 has fixing PR acme/widgets#9"]);
	});
});

describe("work link approval wake", () => {
	const read = (events: string[]) => new Map([["pr acme/widgets#5", { state: "approval", events, readAt: "2026-01-01T00:00:00Z" }]]);

	test("a user-approval event that is gone on the next read never wakes", () => {
		const link: Link = { ref: "acme/widgets#5", kind: "pr", events: ["open"] };
		applyStates([link], read(["open", "user-approval abc1234"]));
		assert.deepEqual(applyStates([link], read(["open"])).woke, []);
		assert.deepEqual(applyStates([link], read(["open"])).woke, []);
	});

	test("the user-approval note names pinning an ask unless pinUserApproval is off", () => {
		const note = () => {
			const link: Link = { ref: "acme/widgets#5", kind: "pr", events: ["open"] };
			applyStates([link], read(["open", "user-approval abc1234"]));
			return applyStates([link], read(["open", "user-approval abc1234"])).woke.join("\n");
		};
		assert.match(note(), /approval at head abc1234: pin an ask for it/);
		const previous = process.env.PI_CODING_AGENT_DIR;
		process.env.PI_CODING_AGENT_DIR = forksAgentDir({ pinUserApproval: false });
		try {
			assert.match(note(), /approval at head abc1234$/m);
		} finally {
			if (previous === undefined) delete process.env.PI_CODING_AGENT_DIR;
			else process.env.PI_CODING_AGENT_DIR = previous;
		}
	});

	test("a user-approval event for a PR an open ask pins gives no wake line", () => {
		const link: Link = { ref: "acme/widgets#5", kind: "pr", events: ["open"] };
		const pinned = ["acme/widgets#5"];
		applyStates([link], read(["open", "user-approval abc1234"]), [], pinned);
		const { woke, urgent } = applyStates([link], read(["open", "user-approval abc1234"]), [], pinned);
		assert.deepEqual(woke, []);
		assert.equal(urgent, false);
	});
});

describe("pinnedFor", () => {
	test("one pinned PR covers every PR of the same work, and none of other work", () => {
		const links: Link[] = [{ ref: "acme/widgets#5", kind: "pr" }, { ref: "acme/widgets#6", kind: "pr" }];
		assert.ok(pinnedFor(links, ["acme/widgets#5"]).includes("acme/widgets#6"));
		assert.deepEqual(pinnedFor(links, ["acme/widgets#9"]), ["acme/widgets#9"]);
	});
});

describe("clickable links", () => {
	const pull = { ref: "o/r#12", kind: "pr", state: "ci-pass" };

	test("linkUrl names the page of a GitHub ref or URL and nothing for other text", () => {
		assert.equal(linkUrl(pull), "https://github.com/o/r/pull/12");
		assert.equal(linkUrl({ ref: "o/r#3", kind: "issue" }), "https://github.com/o/r/issues/3");
		assert.equal(linkUrl({ ref: "https://example.com/t/1", kind: "link" }), "https://example.com/t/1");
		assert.equal(linkUrl({ ref: "TICKET-123", kind: "link" }), undefined);
	});

	test("linkMarkdown links the ref, and leaves plain text where there is no URL or it is over 2000 characters", () => {
		assert.equal(linkMarkdown(pull), "[o/r#12](https://github.com/o/r/pull/12)");
		assert.equal(linkMarkdown({ ref: "TICKET-123", kind: "link" }), "TICKET-123");
		const long = `https://example.com/${"a".repeat(2000)}`;
		assert.equal(linkMarkdown({ ref: long, kind: "link" }), long);
	});

	test("linkBadge wraps the number in a terminal hyperlink only when asked", () => {
		assert.equal(linkBadge([pull]), " #12 ci-pass");
		assert.equal(linkBadge([pull], true), " \x1b]8;;https://github.com/o/r/pull/12\x1b\\#12\x1b]8;;\x1b\\ ci-pass");
	});

	test("linkBadge shows the issue before the PR, each with its state and link", () => {
		const issue = { ref: "o/r#3", kind: "issue", state: "open" };
		assert.equal(linkBadge([issue, pull]), " #3 open #12 ci-pass");
		assert.equal(linkBadge([issue, pull], true), " \x1b]8;;https://github.com/o/r/issues/3\x1b\\#3\x1b]8;;\x1b\\ open \x1b]8;;https://github.com/o/r/pull/12\x1b\\#12\x1b]8;;\x1b\\ ci-pass");
	});
});

describe("parseLink refs without a number", () => {
	test.each(["#12", "#", "acme/widgets", "acme/widgets#", "PR 123", "pr #7", "issue 4", "https://github.com/acme/widgets/pull", "https://github.com/acme/widgets/issues/"])("throws for %s", (ref) => {
		assert.throws(() => parseLink(ref), /without a full ref/);
	});

	test("a URL that is not a GitHub PR or issue stays a link", () => {
		assert.deepEqual(parseLink("https://example.com/a/b"), { ref: "https://example.com/a/b", kind: "link" });
		assert.deepEqual(parseLink("https://github.com/acme/widgets/actions/runs/9"), { ref: "https://github.com/acme/widgets/actions/runs/9", kind: "link" });
	});
});
