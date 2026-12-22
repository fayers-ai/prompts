import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, describe, onTestFinished, test, vi } from "vitest";
import { eventually, tempDir, useEnv, waitForEntry } from "./helpers.ts";
import { LINK_REFRESH_MS } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/work/links.ts";
import { fakeRunner } from "./work/fakes/runner.ts";
import { load, storedFile } from "./work/helpers.ts";

const storedStatus = (agentDir: string, key: string, session = "s1") =>
	JSON.parse(fs.readFileSync(storedFile(agentDir, session), "utf8")).rows.find((row: { key: string }) => row.key === key)?.status;

describe("work", () => {
	useEnv({ PI_CONTEXT_CHILD: undefined, PI_CONTEXT_WORK_FILE: undefined, PI_CONTEXT_WORK_KEY: undefined });

	test("add starts asks up to the cap, then queues with the cap line", async () => {
		const { work, lastWidget, expand } = await load();
		await expand();
		assert.match(await work({ action: "add", key: "a", text: "fix a" }), /started a \(1\/2\)/);
		await work({ action: "add", key: "b", text: "fix b" });
		assert.equal(await work({ action: "add", key: "c", text: "fix c" }), "We're already working on 2 things: a, b. I've queued c and will start it when one finishes.");
		assert.deepEqual(lastWidget(), ["Work \u00b7 2/2", " doing   a \u00b7 b", " queued  c"]);
	});

	test("the widget wraps keys only between keys, with no dot at a line end", async () => {
		const { work, lastWidget, expand } = await load(3);
		await expand();
		for (const key of ["first-key", "second-key", "third-key"]) await work({ action: "add", key, text: key });
		assert.deepEqual(lastWidget(36), ["Work \u00b7 3/3", " doing  first-key \u00b7 second-key", "        third-key"]);
	});

	test("the widget cuts a key longer than a line with an ellipsis, and drops the label column when narrow", async () => {
		const { work, lastWidget, expand } = await load(2);
		await expand();
		for (const key of ["a-very-long-key-name", "b"]) await work({ action: "add", key, text: key });
		assert.deepEqual(lastWidget(24), ["Work \u00b7 2/2", " doing  a-very-long-k...", "        b"]);
		assert.deepEqual(lastWidget(10), ["Work \u00b7 2/2", " doing", "   a-ve...", "   b"]);
	});

	test("the widget paints the header and queued rows dim, as the fork widget does", async () => {
		const { work, widgets, expand } = await load(1);
		await expand();
		for (const key of ["a", "b"]) await work({ action: "add", key, text: key });
		const theme = { fg: (color: string, text: string) => `<${color}>${text}`, bold: (text: string) => text };
		const lines = (widgets.at(-1) as any)({}, theme).render(80);
		assert.match(lines[0], /^<dim>Work/);
		assert.match(lines[2], /<dim>queued/);
	});

	test("done frees a slot and names the next queued ask, and start claims it", async () => {
		const { work, widgets } = await load(1);
		await work({ action: "add", key: "a", text: "fix a" });
		await work({ action: "add", key: "b", text: "fix b" });
		assert.match(await work({ action: "done", key: "a" }), /done a\. Report its outcome to the user in this reply\. Next queued: b/);
		assert.match(await work({ action: "start", key: "b" }), /started b \(1\/1\)/);
		await assert.rejects(work({ action: "add", key: "b", text: "again" }), /already/);
		await work({ action: "done", key: "b" });
		assert.equal(widgets.at(-1), undefined);
	});

	test("add on an open key names the next step for its state", async () => {
		const { work } = await load(1);
		await work({ action: "add", key: "a", text: "fix a" });
		await work({ action: "add", key: "b", text: "fix b" });
		await assert.rejects(work({ action: "add", key: "a", text: "again" }), /a is already doing\. A follow-up joins it/);
		await assert.rejects(work({ action: "add", key: "b", text: "again" }), /b is already queued\. Run `work start b`/);
	});

	test("add on a waiting key resumes it as start does", async () => {
		const { work, pin } = await load(1);
		await work({ action: "add", key: "a", text: "fix a" });
		pin();
		await work({ action: "wait", key: "a" });
		assert.match(await work({ action: "add", key: "a", text: "again" }), /started a/);
		await assert.rejects(work({ action: "add", key: "a", text: "again" }), /a is already doing/);
	});

	test("start of a queued ask at the cap fails, wait frees the slot, and start of a waiting ask closes it out outside the cap", async () => {
		const { work, lastWidget, pin, expand } = await load(1);
		await expand();
		await work({ action: "add", key: "a", text: "fix a" });
		await work({ action: "add", key: "b", text: "fix b" });
		await work({ action: "add", key: "c", text: "fix c" });
		await assert.rejects(work({ action: "start", key: "b" }), /at the cap of 1: finish or wait an ask first\. Doing: a$/);
		pin();
		assert.match(await work({ action: "wait", key: "a" }), /waiting on the user: a\. Next queued: b/);
		assert.match(await work({ action: "wait", key: "a" }), /^a was already waiting, so no slot was freed\. waiting on the user: a\./);
		await work({ action: "start", key: "b" });
		assert.deepEqual(lastWidget(), ["Work \u00b7 1/1", " doing    b", " queued   c", " waiting  a"]);
		assert.equal(await work({ action: "start", key: "a" }), "started a to close it out, outside the cap (1/1)");
		assert.deepEqual(lastWidget(), ["Work \u00b7 1/1", " doing    b", " closing  a", " queued   c"]);
		assert.equal(await work({ action: "add", key: "d", text: "fix d" }), "We're already working on 1 things: b. I've queued d and will start it when one finishes.");
		assert.match(await work({ action: "done", key: "a" }), /done a\. Report its outcome to the user in this reply\.$/);
		assert.match(await work({ action: "done", key: "b" }), /done b\. Report its outcome to the user in this reply\. Next queued: c/);
	});

	test("drop of a doing ask names the next queued ask, and done of a queued ask at the cap names none", async () => {
		const { work } = await load(1);
		for (const key of ["a", "b", "c"]) await work({ action: "add", key, text: `fix ${key}` });
		assert.equal(await work({ action: "done", key: "b" }), "done b. Report its outcome to the user in this reply.");
		assert.match(await work({ action: "drop", key: "a" }), /dropped a\. Next queued: c/);
	});

	test("move puts a queued ask first, or before another queued ask, and done then names it next", async () => {
		const { work, lastWidget, expand } = await load(1);
		await expand();
		for (const key of ["a", "b", "c", "d"]) await work({ action: "add", key, text: `fix ${key}` });
		assert.equal(await work({ action: "move", key: "d" }), "queue: d, b, c");
		assert.equal(await work({ action: "move", key: "b", before: "d" }), "queue: b, d, c");
		assert.equal(await work({ action: "move", key: "b", before: "c" }), "queue: d, b, c");
		assert.deepEqual(lastWidget(), ["Work \u00b7 1/1", " doing   a", " queued  d \u00b7 b \u00b7 c"]);
		assert.match(await work({ action: "done", key: "a" }), /Next queued: d\./);
		await assert.rejects(work({ action: "move", key: "a" }), /a is done, not queued/);
		await assert.rejects(work({ action: "move", key: "b", before: "a" }), /a is done, not queued/);
		await assert.rejects(work({ action: "move", key: "b", before: "b" }), /itself/);
	});

	test("move of a doing ask is a no-op that says it is already doing", async () => {
		const { work } = await load(1);
		await work({ action: "add", key: "a", text: "fix a" });
		await work({ action: "add", key: "b", text: "fix b" });
		assert.equal(await work({ action: "move", key: "a" }), "a is already doing");
		assert.equal(await work({ action: "move", key: "b" }), "queue: b");
		await assert.rejects(work({ action: "move", key: "b", before: "a" }), /a is doing, not queued/);
	});

	test("the cap is per session", async () => {
		const { work, ctxFor } = await load(1);
		await work({ action: "add", key: "a", text: "fix a" });
		assert.match(await work({ action: "add", key: "b", text: "fix b" }, ctxFor("s2")), /started b/);
	});

	test("a new session is told of the open asks of an ended session, and start adopts them", async () => {
		const { ext, work, ctxFor, agentDir } = await load();
		await work({ action: "add", key: "a", text: "fix a" });
		await work({ action: "add", key: "b", text: "fix b" });
		await work({ action: "add", key: "c", text: "fix c" });
		const stored = storedFile(agentDir, "s1");
		fs.writeFileSync(stored, JSON.stringify({ ...JSON.parse(fs.readFileSync(stored, "utf8")), pid: 2 ** 22 + 1 }));
		const next = ctxFor("s2");
		await ext.fire("session_start", { reason: "startup" }, next);
		const message = (await ext.fire("before_agent_start", { prompt: "hi" }, next))?.message;
		assert.match(message.content, /Open work of ended sessions: doing a, b \| queued c/);
		assert.equal(await ext.fire("before_agent_start", { prompt: "again" }, next), undefined);
		assert.match(await work({ action: "start", key: "a" }, next), /started a/);
		assert.doesNotMatch(await work({ action: "list" }, next), /fix b/);
		assert.match(await work({ action: "start", key: "c" }, next), /started c/);
	});

	test("a second open ask on one issue and a day-old waiting ask with no link are stale", async () => {
		const { ext, work, ctx, agentDir } = await load(3);
		await work({ action: "add", key: "a", text: "fix a" });
		await work({ action: "add", key: "b", text: "fix b" });
		const file = storedFile(agentDir, "s1");
		const stored = JSON.parse(fs.readFileSync(file, "utf8"));
		for (const row of stored.rows) row.links = [{ ref: "acme/widgets#7", kind: "issue" }];
		fs.writeFileSync(file, JSON.stringify(stored));
		assert.match(ext.module.workNote(ctx), /b \([^)]*a already links acme\/widgets#7/);
		stored.rows.forEach((row: any) => delete row.links);
		stored.rows.push({ key: "w", text: "x", status: "waiting", at: Date.now() - 25 * 3600 * 1000 });
		fs.writeFileSync(file, JSON.stringify(stored));
		assert.match(ext.module.workNote(ctx), /w \(waiting a day with no link/);
	});

	test("a done reply cues the report, and a live fork on a dropped ask is flagged loose and named on drop", async () => {
		const { ext, work, ctx, pin } = await load(3);
		pin();
		const registry = Symbol.for("pi-context.registry");
		const runs = [{ name: "f", state: "running", task: "", work: "a" }, { name: "b", state: "running", task: "" }];
		(globalThis as any)[registry] = { all: () => runs, live: () => runs };
		try {
			await work({ action: "add", key: "a", text: "fix a" });
			await work({ action: "add", key: "b", text: "fix b" });
			assert.match(await work({ action: "drop", key: "a" }), /Live forks still on it: f/);
			assert.match(ext.module.workNote(ctx), /stale: loose forks \(f on no open ask/);
			assert.match(await work({ action: "done", key: "b" }), /Report its outcome to the user in this reply/);
		} finally {
			delete (globalThis as any)[registry];
		}
	});

	test("a turn flags a doing ask with no fork on it only when the stale set changes", async () => {
		const { ext, work, ctx } = await load();
		await ext.fire("session_start", { reason: "startup" }, ctx);
		await work({ action: "add", key: "a", text: "fix a" });
		assert.match((await ext.fire("before_agent_start", { prompt: "one" }, ctx))?.message.content, /Stale asks.*a \(no live fork or process on it\)/);
		assert.equal(await ext.fire("before_agent_start", { prompt: "two" }, ctx), undefined);
		await work({ action: "add", key: "b", text: "fix b" });
		assert.match((await ext.fire("before_agent_start", { prompt: "three" }, ctx))?.message.content, /Stale asks.*a \(no live fork or process on it\), b \(no/);
	});

	test("a fork waiting for its stub staffs its ask, so the ask is not flagged stale", async () => {
		const registry = Symbol.for("pi-context.registry");
		(globalThis as any)[registry] = { all: () => [], live: () => [], waiting: () => [{ name: "cold-a", task: "t", work: "a", stub: "stub-1", role: "reader", startedAt: 0 }], onChange: () => () => {} };
		try {
			const { ext, work, ctx } = await load();
			await ext.fire("session_start", { reason: "startup" }, ctx);
			await work({ action: "add", key: "a", text: "fix a" });
			assert.equal(await ext.fire("before_agent_start", { prompt: "one" }, ctx), undefined);
		} finally {
			delete (globalThis as any)[registry];
		}
	});

	test("start of a queued ask at the cap names the doing asks whose forks finished", async () => {
		const { work } = await load(1);
		const registry = Symbol.for("pi-context.registry");
		(globalThis as any)[registry] = { all: () => [{ name: "a", state: "done", task: "", endedAt: Date.now() }], live: () => [] };
		try {
			await work({ action: "add", key: "a", text: "fix a" });
			await work({ action: "add", key: "b", text: "fix b" });
			await assert.rejects(work({ action: "start", key: "b" }), /at the cap of 1: finish or wait an ask first\. Doing: a\. Doing asks whose forks finished, so `work wait` or `work done` them: a/);
		} finally {
			delete (globalThis as any)[registry];
		}
	});

	test("a live background process that names an ask backs it, and a finished one does not", async () => {
		let processes = [{ name: "a", command: "sleep 9", status: "running" }];
		const events = { emit: (_event: string, payload: any) => payload?.reply(processes), on: () => () => {} };
		const { ext, work, ctx } = await load(2, tempDir("work-agent"), { events });
		await work({ action: "add", key: "a", text: "fix a" });
		assert.equal(await ext.fire("before_agent_start", { prompt: "one" }, ctx), undefined);
		processes = [{ name: "a", command: "sleep 9", status: "exited" }];
		assert.match((await ext.fire("before_agent_start", { prompt: "two" }, ctx))?.message.content, /a \(no live fork or process on it\)/);
	});

	test("the reply and the note flag a doing ask whose forks all finished, naming live forks with no work key, and a waiting ask a fork finished for", async () => {
		const { ext, work, ctx, pin } = await load(3);
		pin();
		const registry = Symbol.for("pi-context.registry");
		const fork = (name: string, state: string, endedAt?: number) => ({ name, state, task: "", endedAt });
		let runs = [fork("a", "running")];
		(globalThis as any)[registry] = { all: () => runs, live: () => runs.filter((run) => run.state === "running") };
		try {
			await work({ action: "add", key: "a", text: "fix a" });
			await work({ action: "add", key: "b", text: "fix b" });
			assert.doesNotMatch(await work({ action: "list" }), /Stale/);
			await work({ action: "wait", key: "b" });
			runs = [fork("a", "done", Date.now()), fork("b", "done", Date.now() + 1), fork("helper", "running")];
			assert.match(await work({ action: "list" }), /Stale asks.*a \(its forks finished, live forks on no open ask: helper\), b \(a fork finished since it waited\)/);
			assert.match(ext.module.workNote(ctx), /\| stale: a \(its forks finished, live forks on no open ask: helper\), b/);
			runs.push(fork("helper2", "running"));
			assert.doesNotMatch(await work({ action: "list" }), /Stale asks/);
			assert.doesNotMatch(await work({ action: "done", key: "a" }), /a \(its forks/);
		} finally {
			delete (globalThis as any)[registry];
		}
	});

	test("done and drop end an ended session's asks, and the list leaves out a done ask its file keeps", async () => {
		const { ext, work, ctxFor, agentDir } = await load();
		await work({ action: "add", key: "a", text: "fix a" });
		await work({ action: "add", key: "b", text: "fix b" });
		const next = ctxFor("s2");
		assert.match(await work({ action: "done", key: "a" }, next), /^done a\./);
		assert.match(await work({ action: "drop", key: "b" }, next), /^dropped b\./);
		await ext.fire("session_start", { reason: "new" }, ctxFor("s3"));
		assert.equal(await ext.fire("before_agent_start", { prompt: "hi" }, ctxFor("s3")), undefined);
		assert.equal(await work({ action: "list" }, next), "no asks");
		assert.equal(storedStatus(agentDir, "a", "s2"), "done");
	});

	test("a session file without a pid counts as ended", async () => {
		const { ext, work, ctxFor, agentDir } = await load();
		await work({ action: "add", key: "a", text: "fix a" });
		const stored = storedFile(agentDir, "s1");
		fs.writeFileSync(stored, JSON.stringify({ rows: JSON.parse(fs.readFileSync(stored, "utf8")).rows }));
		const next = ctxFor("s2");
		await ext.fire("session_start", { reason: "startup" }, next);
		assert.match((await ext.fire("before_agent_start", { prompt: "hi" }, next))?.message.content, /Open work of ended sessions: doing a/);
	});

	test("a live session's asks are not offered for adoption", async () => {
		const { ext, work, ctxFor, agentDir } = await load();
		await work({ action: "add", key: "a", text: "fix a" });
		const stored = storedFile(agentDir, "s1");
		fs.writeFileSync(stored, JSON.stringify({ ...JSON.parse(fs.readFileSync(stored, "utf8")), pid: process.ppid }));
		const next = ctxFor("s2");
		await ext.fire("session_start", { reason: "startup" }, next);
		assert.equal(await ext.fire("before_agent_start", { prompt: "hi" }, next), undefined);
		await assert.rejects(work({ action: "start", key: "a" }, next), /unknown/);
	});

	test("an earlier session of this process counts as ended", async () => {
		const { ext, work, ctxFor } = await load();
		await work({ action: "add", key: "a", text: "fix a" });
		const next = ctxFor("s2");
		await ext.fire("session_start", { reason: "new" }, next);
		assert.match((await ext.fire("before_agent_start", { prompt: "hi" }, next))?.message.content, /doing a/);
	});

	test("workNote gives the doing count, the cap and the queued asks, and workFull says when the cap is reached", async () => {
		const { ext, work, ctx } = await load(1);
		assert.equal(ext.module.workNote(ctx), "");
		assert.equal(ext.module.workFull(ctx), false);
		await work({ action: "add", key: "a", text: "fix a" });
		assert.equal(ext.module.workFull(ctx), true);
		await work({ action: "add", key: "b", text: "fix b" });
		assert.equal(ext.module.workNote(ctx), "[work: 1/1 | queued: b | stale: a (no live fork or process on it)]");
	});

	test("workWakes holds once for each ask that went stale since it last ran", async () => {
		const { ext, work, ctx } = await load(2);
		await work({ action: "add", key: "a", text: "fix a" });
		assert.deepEqual([ext.module.workWakes(ctx), ext.module.workWakes(ctx)], [true, false]);
		await work({ action: "add", key: "b", text: "fix b" });
		assert.deepEqual([ext.module.workWakes(ctx), ext.module.workWakes(ctx)], [true, false]);
	});

	test("a fork's work key staffs that ask alone, whatever its name and task say, and a resumed fork staffs the one ask its new task names, else its earlier ask", async () => {
		const { ext, work, ctx } = await load(3);
		const registry = Symbol.for("pi-context.registry");
		const runs = [{ name: "helper", state: "running", task: "check things", work: "a" }, { name: "b", state: "running", task: "fix c", work: "a" }, { name: "idle", state: "running", task: "check things" }];
		(globalThis as any)[registry] = { all: () => runs, live: () => runs };
		try {
			for (const key of ["a", "b", "c"]) await work({ action: "add", key, text: `fix ${key}` });
			assert.equal(ext.module.workNote(ctx), "[work: 3/3 | stale: b (no live fork or process on it, live forks on no open ask: idle), c (no live fork or process on it, live forks on no open ask: idle)]");
			assert.deepEqual([ext.module.resumedAsk(ctx, { name: "x", task: "fix c" }, { name: "x", task: "", work: "a" }), ext.module.resumedAsk(ctx, { name: "x", task: "go" }, { name: "x", task: "fix b" }), ext.module.resumedAsk(ctx, { name: "x", task: "b and c" }, { name: "x", task: "", work: "a" })], ["c", "b", "a"]);
		} finally {
			delete (globalThis as any)[registry];
		}
	});

	describe("links", () => {
		const bin = tempDir("work-bin");
		const lines = path.join(bin, "lines.jsonl");
		const calls = path.join(bin, "calls.log");
		const rc = path.join(bin, "rc");
		const broken = path.join(bin, "broken");
		const flaky = path.join(bin, "flaky");
		const missing = path.join(bin, "missing");
		const down = path.join(bin, "down");
		const quiet = path.join(bin, "quiet");
		const kinds = path.join(bin, "kinds");
		const ghCalls = path.join(bin, "gh.log");
		const fake = fakeRunner(bin);
		beforeAll(fake.install);
		afterAll(fake.restore);
		useEnv({ PI_CONTEXT_STREAM_RETRY_MS: "50", PI_CONTEXT_GH_RETRY_MS: "1" });
		const prLine = (ref: string, fields: object) => JSON.stringify({ source: `gh-pr ${ref}`, condition: "timeout", fields: { state: "OPEN", merged: "false", draft: "false", conflicts: "false", ci: "pending", approved: "false", comments: "", ...fields } });
		const issueLine = (ref: string, closed: string) => JSON.stringify({ source: `gh-issue ${ref}`, condition: "timeout", fields: { state: "OPEN", closed, comments: "", prs: "" } });
		const report = (...out: string[]) => (fs.writeFileSync(lines, `${out.join("\n")}\n`), fs.writeFileSync(calls, ""), fake.poke());
		const merged = { state: "CLOSED", merged: "true" };
		const settle = async () => {
			for (let i = 0; i < 20; i++) await new Promise((resolve) => setImmediate(resolve));
		};
		let release = () => {};
		const reset = () => release();

		test("link tracks a PR's state next to its ask, and keeps a ticket untracked", async () => {
			const { work, lastWidget, expand } = await load();
			await expand();
			report(prLine("o/r#12", { ci: "pass" }));
			await work({ action: "add", key: "a", text: "fix a" });
			assert.match(await work({ action: "link", key: "a", ref: "https://github.com/o/r/pull/12" }), /linked a to \[o\/r#12\]\([^)]*\)/);
			await work({ action: "link", key: "a", ref: "TICKET-123" });
			assert.match(fs.readFileSync(calls, "utf8"), /^watch gh-pr o\/r#12 --follow --until merged --timeout 0 --json$/m);
			assert.deepEqual(lastWidget(), ["Work \u00b7 1/2", " doing  a #12 ci-pass"]);
			assert.match(await work({ action: "list" }), /doing a: fix a\n {2}\[o\/r#12\]\([^)]*\) ci-pass\n {2}TICKET-123/);
		});

		test("the stale note offers only actions that work for an ask with an open PR", async () => {
			const { ext, work, ctx } = await load();
			await ext.fire("session_start", { reason: "startup" }, ctx);
			report(prLine("o/r#12", { ci: "pass" }));
			await work({ action: "add", key: "a", text: "fix a" });
			await work({ action: "link", key: "a", ref: "o/r#12", kind: "pr" });
			const note = (await ext.fire("before_agent_start", { prompt: "one" }, ctx))?.message.content;
			assert.match(note, /Stale asks.*a \(/);
			assert.match(note, /`work wait a on pr`/);
			assert.doesNotMatch(note, /`work done`/);
		});

		test("the stale note names work wait only for an ask that can wait", async () => {
			const { ext, work, ctx } = await load();
			await ext.fire("session_start", { reason: "startup" }, ctx);
			await work({ action: "add", key: "a", text: "fix a" });
			const note = (await ext.fire("before_agent_start", { prompt: "one" }, ctx))?.message.content;
			assert.match(note, /Stale asks/);
			assert.doesNotMatch(note, /`work wait/);
			assert.match(note, /`work link a <ref>`/);
		});

		test("done is refused while a linked PR is open, and allowed once it is unlinked", async () => {
			const { work } = await load();
			report(prLine("o/r#12", { ci: "pass" }));
			await work({ action: "add", key: "a", text: "fix a" });
			await work({ action: "link", key: "a", ref: "o/r#12", kind: "pr" });
			await assert.rejects(work({ action: "done", key: "a" }), /a links open PR o\/r#12: call work with action=wait, key=a, on=pr/);
			await work({ action: "unlink", key: "a", ref: "o/r#12" });
			assert.match(await work({ action: "done", key: "a" }), /^done a\./);
		});

		test("done on an ended session's ask with an open PR is refused, and the ask is kept", async () => {
			const { work, ctxFor } = await load();
			report(prLine("o/r#12", { ci: "pass" }));
			await work({ action: "add", key: "a", text: "fix a" });
			await work({ action: "link", key: "a", ref: "o/r#12", kind: "pr" });
			const next = ctxFor("s2");
			await assert.rejects(work({ action: "done", key: "a" }, next), /a links open PR o\/r#12: call work with action=wait, key=a, on=pr/);
			assert.match(await work({ action: "list" }, next), /a: fix a/);
		});

		test("done is allowed on a review ask while its linked PR is open", async () => {
			const { work } = await load();
			report(prLine("o/r#12", { ci: "pass" }));
			await work({ action: "add", key: "a", text: "review a", type: "review" });
			await work({ action: "link", key: "a", ref: "o/r#12", kind: "pr" });
			assert.match(await work({ action: "done", key: "a" }), /^done a\./);
		});

		test("done re-reads a linked PR that merged since its last read", async () => {
			const { work } = await load();
			report(prLine("o/r#12", { ci: "pass" }));
			await work({ action: "add", key: "a", text: "fix a" });
			await work({ action: "link", key: "a", ref: "o/r#12", kind: "pr" });
			report(prLine("o/r#12", merged));
			assert.match(await work({ action: "done", key: "a" }), /^done a\./);
		});

		test("done re-reads only the linked PRs of its own ask", async () => {
			const { work } = await load();
			report(prLine("o/r#12", { ci: "pass" }), prLine("o/r#13", { ci: "pass" }));
			await work({ action: "add", key: "a", text: "fix a", ref: "o/r#12", kind: "pr" });
			await work({ action: "add", key: "b", text: "fix b", ref: "o/r#13", kind: "pr" });
			fs.writeFileSync(lines, `${prLine("o/r#12", merged)}\n${prLine("o/r#13", { ci: "pass" })}\n`);
			fs.writeFileSync(calls, "");
			assert.match(await work({ action: "done", key: "a" }), /^done a\./);
			assert.deepEqual(fs.readFileSync(calls, "utf8").split("\n").filter((line) => line.includes("o/r#13")), []);
		});

		test("link and add refuse a PR that does not exist and name a similarly named repo of the owner, and link one GitHub cannot be read as unverified", async () => {
			const { work } = await load();
			report(prLine("o/r#7", {}));
			fs.writeFileSync(missing, "repos/o/old\nrepos/o/x-memory\n");
			await work({ action: "add", key: "a", text: "fix a" });
			await assert.rejects(work({ action: "link", key: "a", ref: "o/x-memory#7", kind: "pr" }), /o\/x-memory#7 does not exist or GitHub cannot read it\. Did you mean o\/memory#7\?/);
			await assert.rejects(work({ action: "link", key: "a", ref: "o/x-memory#7" }), (error: Error) => /o\/x-memory#7 does not exist.*o\/memory#7/.test(error.message) && !/Say kind/.test(error.message));
			await assert.rejects(work({ action: "link", key: "a", ref: "o/old#7", kind: "pr" }), (error: Error) => /o\/old#7 does not exist or GitHub cannot read it$/.test(error.message));
			await assert.rejects(work({ action: "add", key: "b", text: "fix b", ref: "https://github.com/o/old/pull/7" }), /o\/old#7 does not exist.*\. b was added without the link/);
			assert.doesNotMatch(await work({ action: "list" }), /o\/old/);
			fs.writeFileSync(down, "");
			try {
				assert.match(await work({ action: "link", key: "a", ref: "o/r#7", kind: "pr" }), /linked a to \[o\/r#7\]\([^)]*\) \(unverified: GitHub could not be read\)/);
				assert.match(await work({ action: "add", key: "c", text: "fix c", ref: "o/r#8", kind: "pr" }), /queued c.*\(unverified: GitHub could not be read\)/);
			} finally {
				fs.rmSync(down);
			}
			fs.writeFileSync(missing, "repos/o/r\n");
			try {
				await assert.rejects(work({ action: "link", key: "a", ref: "o/r#7", kind: "pr" }), /does not exist/);
				assert.match(await work({ action: "list" }), /doing a: fix a\n {2}\[o\/r#7\]\([^)]*\)/);
			} finally {
				fs.rmSync(missing);
			}
		});

		test("link says a repo does not exist where gh reports the 404 only in its response body", async () => {
			const { work } = await load();
			fs.writeFileSync(missing, "repos/o/x-memory\n");
			fs.writeFileSync(quiet, "");
			try {
				await work({ action: "add", key: "a", text: "fix a" });
				await assert.rejects(work({ action: "link", key: "a", ref: "o/x-memory#7" }), /o\/x-memory#7 does not exist.*o\/memory#7/);
			} finally {
				fs.rmSync(missing);
				fs.rmSync(quiet);
			}
		});

		test("link and add read the kind of an owner/repo#N ref without one from GitHub, and ask for it where GitHub cannot be read", async () => {
			const { work } = await load();
			report(prLine("o/p#4", {}));
			fs.writeFileSync(kinds, "repos/o/i issues\nrepos/o/p pull\n");
			try {
				await work({ action: "add", key: "a", text: "fix a", ref: "o/i#3" });
				assert.match(await work({ action: "link", key: "a", ref: "o/p#4" }), /linked a to \[o\/p#4\]\([^)]*\)/);
				assert.match(await work({ action: "list" }), /doing a: fix a\n {2}\[o\/i#3\]\([^)]*\).*\n {2}\[o\/p#4\]\([^)]*\)/);
				assert.match(await work({ action: "unlink", key: "a", ref: "o/i#3" }), /unlinked a from \[o\/i#3\]\([^)]*\)/);
				fs.writeFileSync(down, "");
				await assert.rejects(work({ action: "link", key: "a", ref: "o/i#5" }), /GitHub could not be read to tell whether o\/i#5 is a PR or an issue \(error connecting to api\.github\.com\)\. Say kind pr or issue/);
			} finally {
				fs.rmSync(down, { force: true });
				fs.rmSync(kinds);
			}
		});

		test("link says why GitHub could not be read, and retries a secondary rate limit before giving up", async () => {
			const { work } = await load();
			const limited = path.join(bin, "limited");
			fs.writeFileSync(kinds, "repos/o/i issues\n");
			fs.writeFileSync(ghCalls, "");
			try {
				await work({ action: "add", key: "a", text: "fix a" });
				fs.writeFileSync(down, "");
				await assert.rejects(work({ action: "link", key: "a", ref: "o/i#5" }), /GitHub could not be read to tell whether o\/i#5 is a PR or an issue \(error connecting to api\.github\.com\)\. Say kind pr or issue/);
				fs.rmSync(down);
				fs.writeFileSync(limited, "2");
				fs.writeFileSync(ghCalls, "");
				assert.match(await work({ action: "link", key: "a", ref: "o/i#3" }), /linked a to \[o\/i#3\]/);
				assert.equal(fs.readFileSync(ghCalls, "utf8").trim().split("\n").length, 4);
				fs.writeFileSync(limited, "always");
				fs.writeFileSync(ghCalls, "");
				await assert.rejects(work({ action: "link", key: "a", ref: "o/i#4" }), /\(gh: You have exceeded a secondary rate limit/);
				assert.equal(fs.readFileSync(ghCalls, "utf8").trim().split("\n").length, 3);
			} finally {
				fs.rmSync(down, { force: true });
				fs.rmSync(limited, { force: true });
				fs.rmSync(kinds);
			}
		});

		test("link refuses a PR ref that is an issue and an issue ref that is a PR, and checks no other ref with GitHub", async () => {
			const { work } = await load();
			report(prLine("o/r#7", {}));
			fs.writeFileSync(kinds, "repos/o/i issues\nrepos/o/p pull\n");
			await work({ action: "add", key: "a", text: "fix a" });
			try {
				await assert.rejects(work({ action: "link", key: "a", ref: "o/i#3", kind: "pr" }), /o\/i#3 is an issue, not a PR\. Link it with kind issue/);
				await assert.rejects(work({ action: "link", key: "a", ref: "o/p#4", kind: "issue" }), /o\/p#4 is a PR, not an issue\. Link it with kind pr/);
				assert.match(await work({ action: "link", key: "a", ref: "o/p#4", kind: "pr" }), /linked a to \[o\/p#4\]\([^)]*\)/);
			} finally {
				fs.rmSync(kinds);
			}
			fs.writeFileSync(ghCalls, "");
			await work({ action: "link", key: "a", ref: "TICKET-123" });
			assert.equal(fs.readFileSync(ghCalls, "utf8"), "");
		});

		test("merged PRs end an ask waiting on them and wake the lead, and flag a doing ask stale", async () => {
			const sent: any[] = [];
			const { ext, work, ctx } = await load(1, tempDir("work-agent"), { sendMessage: (...args: unknown[]) => sent.push(args) });
			report(prLine("o/r#1", {}), prLine("o/r#2", {}));
			await work({ action: "add", key: "a", text: "fix a", ref: "https://github.com/o/r/pull/1" });
			await work({ action: "add", key: "b", text: "fix b" });
			await work({ action: "link", key: "b", ref: "o/r#2", kind: "pr" });
			await work({ action: "wait", key: "a", on: "pr" });
			report(prLine("o/r#1", { state: "CLOSED", merged: "true" }), prLine("o/r#2", { state: "CLOSED", merged: "true" }));
			await ext.fire("session_start", { reason: "reload" }, ctx);
			await ext.fire("before_agent_start", { prompt: "hi" }, ctx);
			const [message, options] = await waitForEntry(() => sent, ([m]) => /work: done a/.test(m.content), 5000);
			assert.deepEqual(options, { deliverAs: "steer", triggerTurn: true });
			assert.match(message.content, /work: done a, its PRs merged\. Next queued: b\./);
			await eventually(async () => /^queued b: fix b[\s\S]*b \(its PR merged\)/.test(await work({ action: "list" })), 5000);
			assert.doesNotMatch(await work({ action: "list" }), /done a/);
		});

		test("a doing ask whose only PR merged and has no fork ends done", async () => {
			const { ext, work, ctx, agentDir } = await load(1, tempDir("work-agent"));
			report(prLine("o/r#2", {}));
			await work({ action: "add", key: "b", text: "fix b" });
			await work({ action: "link", key: "b", ref: "o/r#2", kind: "pr" });
			report(prLine("o/r#2", { state: "CLOSED", merged: "true" }));
			await ext.fire("session_start", { reason: "reload" }, ctx);
			await ext.fire("before_agent_start", { prompt: "hi" }, ctx);
			await eventually(() => storedStatus(agentDir, "b") === "done", 5000);
		});

		for (const [name, fields, stale] of [
			["a PR blocked only by pending checks", { blocked: "true", labels: "blocked:checks", ci: "pending" }, false],
			["a PR blocked by another label", { blocked: "true", labels: "blocked:other", ci: "pending" }, true],
			["a PR with a stale conflicts label and pending checks", { blocked: "true", labels: "blocked:conflicts", ci: "pending", conflicts: "false" }, false],
			["a PR blocked by conflicts while pending", { blocked: "true", labels: "blocked:conflicts", ci: "pending", conflicts: "true" }, true],
			["a PR blocked with checks failed", { blocked: "true", labels: "blocked:checks", ci: "fail" }, true],
		] as const) {
			test(`${name} ${stale ? "flags" : "does not flag"} its waiting ask stale`, async () => {
				const { ext, work, ctx } = await load(1, tempDir("work-agent"));
				report(prLine("o/r#2", {}));
				await work({ action: "add", key: "b", text: "fix b" });
				await work({ action: "link", key: "b", ref: "o/r#2", kind: "pr" });
				await work({ action: "wait", key: "b", on: "pr" });
				report(prLine("o/r#2", fields));
				await ext.fire("session_start", { reason: "reload" }, ctx);
				await ext.fire("before_agent_start", { prompt: "hi" }, ctx);
				if (stale) await eventually(async () => /stale: b/.test(ext.module.workNote(ctx)), 5000);
				else {
					await settle();
					await new Promise((resolve) => setTimeout(resolve, 300));
					assert.doesNotMatch(ext.module.workNote(ctx), /stale/);
				}
			});
		}

		test("a merged PR's last CI failure does not flag its ask stale for CI", async () => {
			const { ext, work, ctx, agentDir } = await load(1, tempDir("work-agent"));
			report(prLine("o/r#2", {}));
			await work({ action: "add", key: "b", text: "fix b" });
			await work({ action: "link", key: "b", ref: "o/r#2", kind: "pr" });
			report(prLine("o/r#2", { state: "CLOSED", merged: "true", ci: "fail" }));
			await ext.fire("session_start", { reason: "reload" }, ctx);
			await ext.fire("before_agent_start", { prompt: "hi" }, ctx);
			await eventually(() => storedStatus(agentDir, "b") === "done", 5000);
			assert.doesNotMatch(ext.module.workNote(ctx), /failed CI/);
		});

		test("a merged PR ends the ask waiting on it without starting a lead turn when nothing else needs the lead", async () => {
			const sent: any[] = [];
			const { ext, work, ctx } = await load(1, tempDir("work-agent"), { sendMessage: (...args: unknown[]) => sent.push(args) });
			report(prLine("o/r#1", {}));
			await work({ action: "add", key: "a", text: "fix a", ref: "https://github.com/o/r/pull/1" });
			await work({ action: "wait", key: "a", on: "pr" });
			report(prLine("o/r#1", { state: "CLOSED", merged: "true" }));
			await ext.fire("session_start", { reason: "reload" }, ctx);
			await ext.fire("before_agent_start", { prompt: "hi" }, ctx);
			const [message, options] = await waitForEntry(() => sent, () => true, 5000);
			assert.deepEqual(options, { deliverAs: "steer" });
			assert.match(message.content, /work: done a, its PRs merged\.$/);
		});

		test("a merged PR does not end an ask a live fork still staffs", async () => {
			const { ext, work, ctx } = await load(1, tempDir("work-agent"));
			const registry = Symbol.for("pi-context.registry");
			onTestFinished(() => { delete (globalThis as any)[registry]; });
			(globalThis as any)[registry] = { all: () => [{ name: "w", task: "t", work: "a", state: "running", startedAt: 0 }], live: () => [{ name: "w", task: "t", work: "a", state: "running", startedAt: 0 }], onChange: () => () => {} };
			report(prLine("o/r#1", {}));
			await work({ action: "add", key: "a", text: "fix a", ref: "https://github.com/o/r/pull/1" });
			await work({ action: "wait", key: "a", on: "pr" });
			report(prLine("o/r#1", { state: "CLOSED", merged: "true" }));
			await ext.fire("session_start", { reason: "reload" }, ctx);
			await ext.fire("before_agent_start", { prompt: "hi" }, ctx);
			await settle();
			assert.doesNotMatch(await work({ action: "list" }), /done a/);
		});

		test("wait on pr reads a PR linked to an ask that is already done", async () => {
			const { work, pin } = await load();
			report(prLine("o/r#1", {}), prLine("o/r#2", {}));
			await work({ action: "add", key: "a", text: "fix a" });
			await work({ action: "done", key: "a" });
			await work({ action: "link", key: "a", ref: "https://github.com/o/r/pull/1" });
			await work({ action: "link", key: "a", ref: "https://github.com/o/r/pull/2" });
			pin();
			assert.match(await work({ action: "wait", key: "a", on: "pr" }), /a/);
		});

		test("wait on pr reads a PR whose first read printed nothing, as one GitHub request failing in a read does", async () => {
			const { work, pin } = await load();
			fs.rmSync(flaky, { force: true });
			report(prLine("o/r#1", {}), prLine("o/r#8", merged));
			await work({ action: "add", key: "a", text: "fix a" });
			await work({ action: "done", key: "a" });
			await work({ action: "link", key: "a", ref: "https://github.com/o/r/pull/1" });
			await work({ action: "link", key: "a", ref: "https://github.com/o/r/pull/8" });
			fs.rmSync(flaky, { force: true });
			pin();
			assert.match(await work({ action: "wait", key: "a", on: "pr" }), /a/);
		});

		test("wait refuses an ask with no open pinned ask, and wait on pr one whose linked PRs are not all read and open or merged, naming the alternatives", async () => {
			const { work, pin, ctx } = await load();
			report(prLine("o/r#1", { state: "CLOSED" }), prLine("o/r#2", {}));
			await work({ action: "add", key: "a", text: "fix a", ref: "TICKET-123" });
			const keep = "keep the ask doing with a fork on it, or `work drop` it";
			await assert.rejects(work({ action: "wait", key: "a" }), new RegExp(`a: no pinned ask is open\\. Pin the user's decision with the asks tool \\(action add\\) first, then call work wait\\. Never pin a placeholder ask for a decision the user cannot act on yet\\. Where the ask waits on another ask's fix, not the user, \`work link a <owner/repo>#<n> pr\`, then \`work wait a on pr\`, or \`work drop\` it and give its goal to that ask's fork\\. Else ${keep}\\.`));
			await assert.rejects(work({ action: "wait", key: "a", on: "pr" }), /a needs linked PRs or other change links that all read open or merged\. `work link a <ref>`, then `work wait a on pr`, or unlink a closed one, first\. Where another ask's change carries its fix, `work drop` it and give its goal to that ask's fork\. Else keep the ask doing/);
			pin();
			(ctx.sessionManager.getBranch() as object[]).push({ type: "custom", customType: "pending-asks", data: { action: "resolve", id: "a1" } });
			await assert.rejects(work({ action: "wait", key: "a" }), /no pinned ask is open/);
			for (const ref of ["https://github.com/o/r/pull/9", "https://github.com/o/r/pull/1"]) {
				await work({ action: "link", key: "a", ref });
				await assert.rejects(work({ action: "wait", key: "a", on: "pr" }), ref.endsWith("9") ? /could not read o\/r#9 yet, retry/ : /needs linked PRs/);
				await work({ action: "unlink", key: "a", ref });
			}
			await work({ action: "link", key: "a", ref: "https://github.com/o/r/pull/2" });
			assert.match(await work({ action: "wait", key: "a", on: "pr" }), /^waiting on CI, review or merge: a\./);
			pin("a2");
			assert.match(await work({ action: "wait", key: "a" }), /^waiting on the user: a\./);
		});

		test("wait on pr parks an ask whose only links are open issues, refuses a closed one, and ends the ask when its issue closes", async () => {
			const sent: any[] = [];
			const { ext, work, ctx, agentDir } = await load(1, tempDir("work-agent"), { sendMessage: (...args: unknown[]) => sent.push(args) });
			report(issueLine("u/up#5", "false"), issueLine("u/up#6", "true"));
			await work({ action: "add", key: "a", text: "fix a" });
			await work({ action: "link", key: "a", ref: "u/up#6", kind: "issue" });
			await assert.rejects(work({ action: "wait", key: "a", on: "pr" }), /needs linked PRs/);
			await work({ action: "unlink", key: "a", ref: "u/up#6" });
			await work({ action: "link", key: "a", ref: "u/up#5", kind: "issue" });
			assert.match(await work({ action: "wait", key: "a", on: "pr" }), /^waiting on CI, review or merge: a\./);
			report(issueLine("u/up#5", "true"));
			await ext.fire("session_start", { reason: "reload" }, ctx);
			await ext.fire("before_agent_start", { prompt: "hi" }, ctx);
			await waitForEntry(() => sent, () => true, 5000);
			await eventually(() => storedStatus(agentDir, "a") === "done", 5000);
		});

		for (const [name, lines, links] of [
			["a waiting ask with a merged PR and no on", [prLine("o/r#1", { state: "CLOSED", merged: "true" })], ["o/r#1"]],
			["a closed PR beside a merged one", [prLine("o/r#1", { state: "CLOSED", merged: "true" }), prLine("o/r#2", { state: "CLOSED" })], ["o/r#1", "o/r#2"]],
		] as const) {
			test(`${name} ends done`, async () => {
				const { ext, work, ctx, agentDir } = await load(1, tempDir("work-agent"));
				report(...links.map((ref) => prLine(ref, {})));
				await work({ action: "add", key: "a", text: "fix a" });
				for (const ref of links) await work({ action: "link", key: "a", ref, kind: "pr" });
				report(...lines);
				await ext.fire("session_start", { reason: "reload" }, ctx);
				await ext.fire("before_agent_start", { prompt: "hi" }, ctx);
				await eventually(() => storedStatus(agentDir, "a") === "done", 5000);
			});
		}

		test("wait on a merged PR and unlink of the last unmerged PR end the ask at once", async () => {
			const { work } = await load();
			report(prLine("o/r#1", merged), prLine("o/r#2", {}));
			await work({ action: "add", key: "a", text: "fix a", ref: "https://github.com/o/r/pull/1" });
			assert.match(await work({ action: "wait", key: "a", on: "pr" }), /work: done a, its PRs merged/);
			await work({ action: "add", key: "b", text: "fix b", ref: "https://github.com/o/r/pull/1" });
			await work({ action: "link", key: "b", ref: "https://github.com/o/r/pull/2" });
			await work({ action: "wait", key: "b", on: "pr" });
			assert.match(await work({ action: "unlink", key: "b", ref: "o/r#2" }), /work: done b, its PRs merged/);
		});

		test("wait on pr refuses an ask with a merged PR and a closed unmerged one", async () => {
			const { work, agentDir } = await load();
			report(prLine("o/r#1", merged), prLine("o/r#2", { state: "CLOSED" }));
			await work({ action: "add", key: "a", text: "fix a", ref: "https://github.com/o/r/pull/1" });
			await work({ action: "link", key: "a", ref: "https://github.com/o/r/pull/2" });
			await assert.rejects(work({ action: "wait", key: "a", on: "pr" }), /needs linked PRs/);
			assert.equal(storedStatus(agentDir, "a"), "done");
		});

		test("a closed PR is still read, so a reopen shows, and a failed read keeps the lines it printed", async () => {
			const { ext, work, ctx, lastWidget, expand } = await load(1, tempDir("work-agent"), { sendMessage: () => {} });
			await expand();
			report(prLine("o/r#3", { state: "CLOSED" }));
			await work({ action: "add", key: "a", text: "fix a", ref: "https://github.com/o/r/pull/3" });
			report(prLine("o/r#3", { ci: "pass" }));
			fs.writeFileSync(rc, "1");
			try {
				await ext.fire("session_start", { reason: "reload" }, ctx);
				await ext.fire("before_agent_start", { prompt: "hi" }, ctx);
				await waitForEntry(() => [lastWidget()], (lines) => lines?.join("").includes("#3 ci-pass"), 5000);
			} finally {
				fs.rmSync(rc);
			}
		});

		test("the timer's read clears a conflict note once the PR reads clean, even right after a read at another phase", async () => {
			const { ext, work, ctx } = await load(1, tempDir("work-agent"), { sendMessage: () => {} });
			report(prLine("o/r#1", { conflicts: "true" }));
			await work({ action: "add", key: "a", text: "fix a", ref: "https://github.com/o/r/pull/1" });
			await work({ action: "wait", key: "a", on: "pr" });
			assert.match(await work({ action: "list" }), /\[o\/r#1\]\([^)]*\) conflicts/);
			vi.useFakeTimers({ toFake: ["setInterval", "clearInterval", "Date"], now: Date.now() });
			try {
				await ext.fire("session_start", { reason: "startup" }, ctx);
				vi.advanceTimersByTime(1000);
				await ext.fire("before_agent_start", { prompt: "hi" }, ctx);
				await eventually(() => fs.readFileSync(calls, "utf8").includes("o/r#1"), 5000);
				await settle();
				report(prLine("o/r#1", {}));
				vi.advanceTimersByTime(LINK_REFRESH_MS - 1000);
				for (let i = 0; i < 100 && /\[o\/r#1\]\([^)]*\) conflicts/.test(await work({ action: "list" })); i++) await settle();
				assert.doesNotMatch(await work({ action: "list" }), /\[o\/r#1\]\([^)]*\) conflicts/);
			} finally {
				vi.useRealTimers();
			}
		});

		test("a forced read reads only refs with no state yet", async () => {
			const { work } = await load();
			report(prLine("o/r#1", {}), prLine("o/r#2", {}));
			await work({ action: "add", key: "a", text: "fix a", ref: "https://github.com/o/r/pull/1" });
			report(prLine("o/r#1", {}), prLine("o/r#2", {}));
			await work({ action: "link", key: "a", ref: "https://github.com/o/r/pull/2" });
			await work({ action: "link", key: "a", ref: "TICKET-1" });
			assert.equal(fs.readFileSync(calls, "utf8"), "watch gh-pr o/r#2 --follow --until merged --timeout 0 --json\n");
		});

		test("a ref that fails the read is read alone, so later refs still get their state", async () => {
			const { work } = await load();
			report(prLine("o/r#2", { ci: "pass" }));
			await work({ action: "add", key: "a", text: "fix a", ref: "https://github.com/o/r/pull/9" });
			report(prLine("o/r#2", { ci: "pass" }));
			await work({ action: "link", key: "a", ref: "https://github.com/o/r/pull/2" });
			const [batch, ...retries] = fs.readFileSync(calls, "utf8").trim().split("\n").map((line) => line.split(" ").slice(2, -6).join(" "));
			assert.equal(batch, "o/r#9 o/r#2");
			assert.deepEqual(retries.sort(), ["o/r#2", "o/r#9"]);
			assert.match(await work({ action: "list" }), /\[o\/r#9\]\([^)]*\)\n {2}\[o\/r#2\]\([^)]*\) ci-pass/);
		});

		test("a link made while a read runs is read after it, and an ask it ends wakes the lead", async () => {
			const sent: any[] = [];
			const { ext, work, ctx } = await load(2, tempDir("work-agent"), { sendMessage: (...args: unknown[]) => sent.push(args) });
			report(prLine("o/r#1", {}));
			await work({ action: "add", key: "a", text: "fix a", ref: "https://github.com/o/r/pull/1" });
			await work({ action: "wait", key: "a", on: "pr" });
			await work({ action: "add", key: "b", text: "fix b" });
			report(prLine("o/r#1", merged), prLine("o/r#2", { ci: "fail" }));
			release = fake.hold();
			try {
				await ext.fire("session_start", { reason: "reload" }, ctx);
				await ext.fire("before_agent_start", { prompt: "hi" }, ctx);
				await work({ action: "link", key: "b", ref: "https://github.com/o/r/pull/2" });
			} finally {
				reset();
			}
			assert.match(await work({ action: "list" }), /\[o\/r#2\]\([^)]*\) ci-fail/);
			await eventually(() => sent.some(([message]) => /work: done a, its PRs merged/.test(message.content)), 5000);
		});

		test("shutdown stops a running read, which then writes and sends nothing", async () => {
			const sent: any[] = [];
			const { ext, work, ctx } = await load(2, tempDir("work-agent"), { sendMessage: (...args: unknown[]) => sent.push(args) });
			report(prLine("o/r#1", {}));
			await work({ action: "add", key: "a", text: "fix a", ref: "https://github.com/o/r/pull/1" });
			await work({ action: "wait", key: "a", on: "pr" });
			release = fake.hold();
			report(prLine("o/r#1", merged));
			try {
				await ext.fire("session_start", { reason: "reload" }, ctx);
				await ext.fire("before_agent_start", { prompt: "hi" }, ctx);
				await ext.fire("session_shutdown", {}, ctx);
				await settle();
			} finally {
				reset();
			}
			assert.deepEqual(sent, []);
			assert.match(await work({ action: "list" }), /^waiting a/);
		});

		test("a link whose stream fails in a row flags its waiting ask stale and wakes the lead, and a good read clears it", async () => {
			const sent: any[] = [];
			const { ext, work, ctx } = await load(2, tempDir("work-agent"), { sendMessage: (...args: unknown[]) => sent.push(args) });
			report(prLine("o/r#1", {}));
			await work({ action: "add", key: "a", text: "fix a", ref: "https://github.com/o/r/pull/1" });
			await work({ action: "wait", key: "a", on: "pr" });
			const readUntil = async (done: () => boolean) => {
				const deadline = Date.now() + 10_000;
				while (!done() && Date.now() < deadline) {
					await ext.fire("session_start", { reason: "reload" }, ctx);
					await ext.fire("before_agent_start", { prompt: "hi" }, ctx);
					await new Promise((resolve) => setTimeout(resolve, 50));
				}
			};
			fs.writeFileSync(broken, "");
			await readUntil(() => sent.length > 0);
			const [message, options] = sent[0];
			assert.deepEqual(options, { deliverAs: "steer", triggerTurn: true });
			assert.match(message.content, /a \(o\/r#1 could not be read 3 times in a row: check it still exists\)/);
			fs.rmSync(broken);
			await readUntil(() => !ext.module.workNote(ctx).includes("stale"));
			assert.equal(ext.module.workNote(ctx), "[work: 0/2]");
			const cleared = sent.map(([note]) => note.content).find((text) => /no longer stale/.test(text));
			assert.match(cleared, /no longer stale: a \(o\/r#1 could not be read 3 times in a row/);
		});

		test("a read that moves an ask to waiting on its PR wakes the lead to start the next queued ask", async () => {
			const registry = Symbol.for("pi-context.registry");
			(globalThis as any)[registry] = { all: () => [{ name: "w", task: "fix a", work: "a", state: "done", endedAt: Date.now() }], live: () => [], onChange: () => () => {} };
			try {
				const sent: any[] = [];
				const { work } = await load(1, tempDir("work-agent"), { sendMessage: (...args: unknown[]) => sent.push(args) });
				report(prLine("o/r#1", { ci: "pass" }));
				await work({ action: "add", key: "a", text: "fix a" });
				await work({ action: "add", key: "b", text: "fix b" });
				await work({ action: "link", key: "a", ref: "https://github.com/o/r/pull/1" });
				const [message, options] = await waitForEntry(() => sent, () => true, 5000);
				assert.deepEqual(options, { deliverAs: "steer", triggerTurn: true });
				assert.match(message.content, /work: a waits on its PRs\. Next queued: b\. Start it now\./);
			} finally {
				delete (globalThis as any)[registry];
			}
		});

		test("an ask whose fork ended blocked on the user stays doing when its PR merges", async () => {
			const registry = Symbol.for("pi-context.registry");
			(globalThis as any)[registry] = { all: () => [{ name: "w", task: "fix a", work: "a", state: "blocked", endedAt: Date.now() }], live: () => [], onChange: () => () => {} };
			try {
				const { work } = await load(1, tempDir("work-agent"));
				report(prLine("o/r#1", merged));
				await work({ action: "add", key: "a", text: "fix a" });
				assert.doesNotMatch(await work({ action: "link", key: "a", ref: "https://github.com/o/r/pull/1" }), /its PRs merged/);
				assert.match(await work({ action: "list" }), /^doing a: fix a/);
			} finally {
				delete (globalThis as any)[registry];
			}
		});

		test("the PR a finished fork's reply names links to the ask it staffed", async () => {
			const registry = Symbol.for("pi-context.registry");
			const listeners: ((run: object) => void)[] = [];
			(globalThis as any)[registry] = { all: () => [], live: () => [], onChange: (listener: (run: object) => void) => (listeners.push(listener), () => {}) };
			try {
				const { ext, work, ctx, lastWidget, expand } = await load();
				await expand();
				report(prLine("o/r#7", { ci: "fail" }));
				await work({ action: "add", key: "a", text: "fix a" });
				await ext.fire("session_start", { reason: "startup" }, ctx);
				for (const listener of listeners) listener({ name: "w", work: "a", endedAt: Date.now(), ref: "rc-fork-w-1", replyRef: "https://github.com/o/r/pull/7" });
				await waitForEntry(() => [lastWidget()], (lines) => lines?.join("").includes("#7 ci-fail"), 5000);
			} finally {
				delete (globalThis as any)[registry];
			}
		});

		test("a resumed fork's reply that names a PR an earlier ask already merged does not end its new ask", async () => {
			const registry = Symbol.for("pi-context.registry");
			const listeners: ((run: object) => void)[] = [];
			const run = { name: "w", task: "fix b", work: "b", state: "done", endedAt: Date.now(), ref: "rc-fork-w-2", replyRef: "https://github.com/o/r/pull/7" };
			(globalThis as any)[registry] = { all: () => [run], live: () => [], onChange: (listener: (run: object) => void) => (listeners.push(listener), () => {}) };
			try {
				const { ext, work, ctx } = await load();
				report(prLine("o/r#7", merged));
				await work({ action: "add", key: "a", text: "fix a" });
				await work({ action: "link", key: "a", ref: "https://github.com/o/r/pull/7" });
				await work({ action: "done", key: "a" });
				await work({ action: "add", key: "b", text: "fix b" });
				await ext.fire("session_start", { reason: "startup" }, ctx);
				for (const listener of listeners) listener(run);
				await settle();
				assert.match(await work({ action: "list" }), /^doing b: fix b$/m);
			} finally {
				delete (globalThis as any)[registry];
			}
		});

		test("wait on pr does not bring back a PR the user unlinked from an ended fork's reply", async () => {
			const registry = Symbol.for("pi-context.registry");
			const run = { name: "w", work: "a", state: "done", endedAt: Date.now(), replyRef: "https://github.com/o/r/pull/1" };
			(globalThis as any)[registry] = { all: () => [run], live: () => [], onChange: () => () => {} };
			try {
				const { work, pin } = await load();
				report(prLine("o/r#1", { state: "CLOSED" }), prLine("o/r#2", {}));
				await work({ action: "add", key: "a", text: "fix a" });
				await work({ action: "link", key: "a", ref: "https://github.com/o/r/pull/1" });
				await work({ action: "unlink", key: "a", ref: "https://github.com/o/r/pull/1" });
				await work({ action: "link", key: "a", ref: "https://github.com/o/r/pull/2" });
				pin();
				assert.match(await work({ action: "wait", key: "a", on: "pr" }), /waiting on CI, review or merge: a\./);
			} finally {
				delete (globalThis as any)[registry];
			}
		});

		test("a fork ending does not link a PR the user unlinked from its ask", async () => {
			const registry = Symbol.for("pi-context.registry");
			const listeners: ((run: object) => void)[] = [];
			(globalThis as any)[registry] = { all: () => [], live: () => [], onChange: (listener: (run: object) => void) => (listeners.push(listener), () => {}) };
			try {
				const { ext, work, ctx } = await load();
				report(prLine("o/r#1", { state: "CLOSED" }));
				await work({ action: "add", key: "a", text: "fix a" });
				await work({ action: "link", key: "a", ref: "https://github.com/o/r/pull/1" });
				await work({ action: "unlink", key: "a", ref: "https://github.com/o/r/pull/1" });
				await ext.fire("session_start", { reason: "startup" }, ctx);
				for (const listener of listeners) listener({ name: "w", work: "a", endedAt: Date.now(), ref: "rc-fork-w-1", replyRef: "https://github.com/o/r/pull/1" });
				await settle();
				assert.doesNotMatch(await work({ action: "list" }), /#1/);
			} finally {
				delete (globalThis as any)[registry];
			}
		});
	});

	test("a delegate tracks no asks", async () => {
		process.env.PI_CONTEXT_CHILD = "/handshake.json";
		const { ext } = await load();
		assert.equal(ext.tools.work, undefined);
	});
});
