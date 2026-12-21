import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { afterAll, afterEach, beforeAll, beforeEach, describe, test } from "vitest";
import { tempDir } from "./helpers.ts";
import { addAsks } from "./work/asks.ts";
import { AUTO_RESUME_LIMIT, processStart, registryOf } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/registry.ts";
import { registerForkList } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/forks/list.ts";
import { LiveView } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/live-view.ts";
import { TEAM_TURNS } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/forks/budget.ts";
import { agentDir, FORKS_FILE, limit, branch, eventually, childStarted, reopen, start, fork, resetForks, SETTLE_MS } from "./fork-harness.ts";

describe("fork tool", () => {
	beforeEach(resetForks);

	describe("in the background", () => {
		const unhandled: unknown[] = [];
		const onUnhandled = (reason: unknown) => unhandled.push(reason);
		beforeAll(() => void process.on("unhandledRejection", onUnhandled));
		afterAll(() => void process.off("unhandledRejection", onUnhandled));

		test("returns at once and wakes main with the result when the run ends", async () => {
			const { tool, sent, appended } = await start({ task: "STUB_REPORT", name: "bg" });
			assert.equal(tool.content[0].text, "started fork bg (background)");
			await eventually(() => sent.length > 0);
			assert.deepEqual(sent, [[{ customType: "pi-context-results", content: "[fork bg done] body line ref rc-fork-bg-call-id\n0 forks still running.", display: false, details: { forks: [{ name: "bg", outcome: "done", state: "done", ref: "rc-fork-bg-call-id", replyRef: "rc-fork-x" }], footer: "0 running", wakes: true } }, { deliverAs: "steer", triggerTurn: true }]]);
			assert.equal(registryOf().all().find((run) => run.name === "bg")?.state, "done");
			assert.deepEqual(appended, [["result-cap", { ref: "rc-fork-bg-call-id", text: "OUTCOME done ref:rc-fork-x\nbody line" }]]);
		});

		test("a run whose result cannot be saved is still finished and wakes main", async () => {
			const { sent } = await start({ task: "STUB_REPORT", name: "nosave" }, process.cwd(), undefined, () => {
				throw new Error("stale");
			});
			await eventually(() => sent.length > 0);
			assert.equal(registryOf().all().find((run) => run.name === "nosave")?.state, "done");
			assert.equal(sent.length, 1);
		});

		test("a crashing child wakes main with an error and raises no unhandled rejection", async () => {
			const { sent } = await start({ task: "STUB_CRASH", name: "boom" });
			await eventually(() => sent.length > 0);
			assert.match(sent[0][0].content, /^\[fork boom failed\] .*ref/);
			assert.equal(registryOf().all().find((run) => run.name === "boom")?.state, "failed");
			assert.deepEqual(unhandled, []);
		});

		test("fork_steer on a cold worker still waiting for its stub holds the message until the worker starts", async () => {
			const { tools, ctx, appended, launch } = await start({ task: "STUB_REPORT", name: "lead", model: "prov/cheap" });
			const receipt = await launch({ task: "STUB_STEER", name: "waiter", model: "prov/cheap" });
			assert.match(receipt.content[0].text, /waiter starts when stub-/);
			assert.match((await tools.fork_steer.execute("s", { name: "waiter", message: "also check zz" }, undefined, undefined, ctx)).content[0].text, /^held the message for fork waiter until it starts/);
			await eventually(() => registryOf().all().find((run) => run.name === "waiter")?.state === "done");
			assert.match(JSON.stringify(appended), /steered: also check zz/);
		});

		test("a cold worker whose stub went unused past the provider's cache lifetime rebuilds the stub", async () => {
			const { tools, ctx, sent } = await start({ task: "STUB_REPORT", name: "early", model: "prov/cheap" });
			await eventually(() => sent.length > 0);
			const stubs = path.join(agentDir, "pi-context", "stubs");
			const old = new Date(Date.now() - 31 * 60_000);
			for (const hash of fs.readdirSync(stubs)) fs.utimesSync(path.join(stubs, hash), old, old);
			await tools.fork.execute("call-2", { task: "STUB_REPORT", name: "late", model: "prov/cheap" }, undefined, undefined, ctx);
			await eventually(() => sent.length > 1);
			assert.equal(registryOf().all().some((run) => run.name.startsWith("stub-")), false);
			assert.ok(Date.now() - fs.statSync(path.join(stubs, fs.readdirSync(stubs).find((entry) => !entry.includes(".lock"))!)).mtimeMs < 60_000, "the late worker published a fresh stub");
			assert.equal(registryOf().all().find((run) => run.name === "late")?.state, "done");
		});

		test("a cold worker that waits on another build of a stale stub starts only once the new stub is published", async () => {
			const { launch, sent } = await start({ task: "STUB_REPORT", name: "early", model: "prov/cheap" });
			await eventually(() => sent.length > 0);
			const stubs = path.join(agentDir, "pi-context", "stubs");
			const [hash] = fs.readdirSync(stubs), dir = path.join(stubs, hash), lock = `${dir}.lock`;
			const old = new Date(Date.now() - 31 * 60_000);
			fs.utimesSync(dir, old, old);
			fs.writeFileSync(lock, "other");
			await launch({ task: "STUB_REPORT", name: "late", model: "prov/cheap" });
			await new Promise((resolve) => setTimeout(resolve, 300));
			assert.equal(registryOf().all().find((run) => run.name === "late"), undefined);
			fs.utimesSync(dir, new Date(), new Date());
			fs.rmSync(lock);
			await eventually(() => registryOf().all().find((run) => run.name === "late")?.state === "done");
		});

		test("a fork over the installed limit of its pool returns a queued receipt and starts when a running one finishes, an urgent one starts at once, and a writer starts while readers fill theirs", async () => {
			limit(1);
			const gate = path.join(agentDir, "gate-queue");
			const { sent, launch } = await start({ task: `STUB_GATE:${gate}`, name: "first" });
			const queued = await launch({ task: "STUB_REPORT", name: "second" });
			assert.equal(queued.content[0].text, "queued fork second (background): starts when a running fork finishes, at normal priority");
			assert.equal((await launch({ task: "STUB_REPORT", name: "urgent", priority: "urgent" })).content[0].text, "started fork urgent (background)");
			assert.equal((await launch({ task: "STUB_REPORT", name: "writer", role: "writer", target: fs.realpathSync(tempDir("pi-context-pools")) })).content[0].text, "started fork writer (background)");
			await eventually(() => sent.length === 2);
			const opened = Date.now(); fs.writeFileSync(gate, "");
			await eventually(() => sent.length === 4);
			assert.deepEqual(sent.map(([message]) => message.content.split("]")[0]).slice(2), ["[fork first done", "[fork second done"]);
			assert.ok(registryOf().all().find((run) => run.name === "second")!.startedAt >= opened, "a queued fork's time starts when it gets a slot");
		});

		test("a cold worker's receipt says started, or queued when no slot is free, and a waiting one names the stub it waits for", async () => {
			limit(1); const gate = path.join(agentDir, "gate-cold-queue");
			assert.match((await start({ task: `STUB_GATE:${gate}`, name: "holder", model: "prov/cheap" })).tool.content[0].text, /^started cold worker holder on prov\/cheap \(no shared context\) \(background\)$/);
			const { launch } = await start({ task: "STUB_REPORT", name: "later", model: "prov/cheap" });
			assert.match((await launch({ task: "STUB_REPORT", name: "blocked", model: "prov/cheap" })).content[0].text, /^queued cold worker blocked on prov\/cheap \(no shared context\) \(background\): starts when a running fork finishes|^waiting cold worker blocked on prov\/cheap \(no shared context\) \(background\)\nblocked starts when stub-\w+ is published$/);
			fs.writeFileSync(gate, ""); await eventually(() => ["holder", "later", "blocked"].every((name) => registryOf().all().find((run) => run.name === name)?.state === "done"), SETTLE_MS);
		});
		test("the first cold worker for a key starts at once and its prefix becomes the stub the next cold worker copies, while two first workers never both publish", async () => {
			const gate = path.join(agentDir, "gate-first-worker");
			const stubs = path.join(agentDir, "pi-context", "stubs");
			const { tool, launch } = await start({ task: `STUB_GATE:${gate}`, name: "first", model: "prov/first" });
			assert.match(tool.content[0].text, /^started cold worker first on prov\/first \(no shared context\) \(background\)$/);
			const published = () => fs.existsSync(stubs) && fs.readdirSync(stubs).some((entry) => !entry.includes(".lock") && fs.existsSync(path.join(stubs, entry, "session")));
			await eventually(published);
			assert.equal(registryOf().all().find((run) => run.name === "first")?.state, "running", "the stub is published while the first worker still runs");
			assert.equal(fs.readdirSync(stubs).filter((entry) => entry.includes(".lock")).length, 0, "the lock is released once the stub is published");
			assert.match((await launch({ task: "STUB_REPORT", name: "second", model: "prov/first" })).content[0].text, /^started cold worker second on prov\/first/);
			assert.equal(registryOf().all().some((run) => run.name.startsWith("stub-")), false, "no stub build runs");
			const [a, b] = await Promise.all([launch({ task: `STUB_GATE:${gate}`, name: "racea", model: "prov/race" }), launch({ task: `STUB_GATE:${gate}`, name: "raceb", model: "prov/race" })]);
			assert.match(a.content[0].text + b.content[0].text, /started cold worker race[ab]/);
			await eventually(() => fs.readdirSync(stubs).filter((entry) => !entry.includes(".lock") && !entry.endsWith(".tmp")).length === 2);
			fs.writeFileSync(gate, "");
			await eventually(() => ["first", "second", "racea", "raceb"].every((name) => registryOf().all().find((run) => run.name === name)?.state === "done"), SETTLE_MS);
		});

		test("fork_list shows a cold worker waiting for the stub of a queued first worker, naming the stub and its ask", async () => {
			limit(1); const gate = path.join(agentDir, "gate-stub-list");
			const { launch } = await start({ task: `STUB_GATE:${gate}`, name: "holder" }, addAsks(agentDir, tempDir("work-stub-list"), ["ask-b"]));
			await launch({ task: "STUB_REPORT", name: "first", model: "prov/cheap" });
			await launch({ task: "STUB_REPORT", name: "blocked", model: "prov/cheap", work: "ask-b" });
			const tools: Record<string, any> = {};
			registerForkList({ registerTool: (tool: any) => (tools[tool.name] = tool) } as any, new LiveView());
			const text = await tools.fork_list.execute("l", {}, undefined, undefined, {}).then((result: any) => result.content[0].text, (error: Error) => error.message).finally(() => fs.writeFileSync(gate, ""));
			assert.match(text, /^blocked \[reader \u00b7 cheap\] queued: waiting for stub build \u00b7 \d+s \u00b7 ask ask-b$/m);
			await eventually(() => ["first", "blocked"].every((name) => registryOf().all().find((run) => run.name === name)?.state === "done"), SETTLE_MS);
		});
		test("fork_list names why a queued fork waits", async () => {
			limit(1); const gate = path.join(agentDir, "gate-reason");
			const { launch } = await start({ task: `STUB_GATE:${gate}`, name: "holder" }, agentDir);
			await launch({ task: "STUB_REPORT", name: "later" });
			const tools: Record<string, any> = {};
			registerForkList({ registerTool: (tool: any) => (tools[tool.name] = tool) } as any, new LiveView());
			const text = await tools.fork_list.execute("l", {}, undefined, undefined, {}).then((result: any) => result.content[0].text).finally(() => fs.writeFileSync(gate, ""));
			assert.match(text, /^later \[.*\] queued: no (reader|writer) slot \(1\/1\)/m);
			await eventually(() => registryOf().all().find((run) => run.name === "later")?.state === "done", SETTLE_MS);
		});
		test("a queued team that fails when maxLive drops below 2 is not kept as queued", async () => {
			limit(3);
			const gate = path.join(agentDir, "gate-team-limit");
			const { sent, launch } = await start({ task: `STUB_GATE:${gate}`, name: "t0", role: "team" }, agentDir);
			await launch({ task: `STUB_GATE:${gate}`, name: "t1", role: "team" });
			await launch({ task: "STUB_REPORT", name: "t2", role: "team" });
			const run = () => registryOf().all().find((candidate) => candidate.name === "t2")!;
			assert.ok(run().queued);
			limit(1);
			await eventually(() => run().state === "failed");
			assert.equal(run().queued, undefined);
			assert.equal(fs.existsSync(path.join(run().files!, "queued-entries.json")), false);
			fs.writeFileSync(gate, "");
			await eventually(() => sent.length === 3);
		});

		test("a team resumed with a new task and no turns gets the default team budget", async () => {
			limit(2);
			const { tools, ctx } = await fork({ task: "STUB_REPORT", name: "crew", role: "team" }, agentDir);
			await eventually(() => registryOf().all().find((run) => run.name === "crew")?.state === "done");
			await tools.fork_resume.execute("r", { name: "crew", task: "STUB_REPORT" }, undefined, undefined, ctx);
			assert.equal(registryOf().all().find((run) => run.name === "crew")!.turnLimit, TEAM_TURNS);
		});

		test("a team fork under a maxLive of 1 is refused at once", async () => {
			limit(1);
			assert.equal((await start({ task: "x", role: "team" })).tool.message, "A team needs a writer pool of 2 or more: set [forks] max_live in config.toml.");
		});

		test("a missing or invalid forks.json leaves the limit at 10", async () => {
			for (const value of [undefined, 0, -1, 1.5, "2"]) {
				value === undefined ? fs.rmSync(FORKS_FILE, { force: true }) : limit(value);
				const gate = path.join(agentDir, `gate-default-${String(value)}`);
				const names = Array.from({ length: 11 }, (_, at) => `d${at}`);
				const { launch } = await start({ task: `STUB_GATE:${gate}`, name: names[0] });
				const receipts = [];
				for (const name of names.slice(1)) receipts.push((await launch({ task: `STUB_GATE:${gate}`, name })).content[0].text);
				assert.deepEqual(receipts.map((text) => text.split(" ")[0]), [...Array(9).fill("started"), "queued"]);
				fs.writeFileSync(gate, "");
				await eventually(() => registryOf().live().length === 0);
				registryOf().restore([]);
			}
		});

		test("fork_cancel stops a queued fork before it starts", async () => {
			limit(1);
			const { tools, sent, launch } = await start({ task: "STUB_HANG", name: "busy" });
			await launch({ task: "STUB_REPORT", name: "waiting" });
			const snapshot = path.join(registryOf().all().find((run) => run.name === "waiting")!.files!, "queued-entries.json");
			assert.equal(fs.existsSync(snapshot), true);
			await tools.fork_cancel.execute("c", { name: "waiting" }, undefined, undefined, {});
			await tools.fork_cancel.execute("c", { name: "busy" }, undefined, undefined, {});
			await new Promise((resolve) => setTimeout(resolve, 100));
			assert.deepEqual(sent, []);
			assert.equal(registryOf().all().find((run) => run.name === "waiting")?.state, "cancelled");
			assert.equal(fs.existsSync(snapshot), false);
		});

		test("fork_resume without a task on a cancelled fork says it is cancelled and needs a task", async () => {
			const { tools } = await start({ task: "STUB_HANG", name: "slow" });
			await tools.fork_cancel.execute("c", { name: "slow" }, undefined, undefined, {});
			await assert.rejects(tools.fork_resume.execute("r", { name: "slow" }, undefined, undefined, {}), (error: Error) => /fork slow is cancelled/.test(error.message) && /fork_resume with a task/.test(error.message) && /restate/.test(error.message) && !/work ask key/.test(error.message));
		});

		test("fork_cancel stops a live run without waking main", async () => {
			const { tools, sent } = await start({ task: "STUB_HANG", name: "slow" });
			const cancelled = await tools.fork_cancel.execute("c", { name: "slow" }, undefined, undefined, {});
			assert.equal(cancelled.content[0].text, "cancelled fork slow");
			assert.equal(registryOf().all().find((run) => run.name === "slow")?.state, "cancelled");
			await assert.rejects(tools.fork_cancel.execute("c", { name: "slow" }, undefined, undefined, {}), /no live background fork slow/);
			await new Promise((resolve) => setTimeout(resolve, 100));
			assert.deepEqual(sent, []);
		});

		describe("named lead refs", () => {
			const capped = (ref: string) => ({ type: "custom", id: ref, customType: "result-cap", data: { ref, text: `text of ${ref}` } });
			beforeEach(() => {
				branch.splice(3, 0, capped("rc-held") as any);
				branch.push(capped("rc-new") as any);
			});
			afterEach(() => {
				branch.splice(3, 1);
				branch.pop();
			});
			const prompt = (tool: any) => JSON.parse(tool.content[0].text.split("\n")[0].replace(/^echo: /, "")).prompt as string;

			test("a warm fork gets only the refs its copied session lacks", async () => {
				const text = prompt((await fork({ task: "STUB_INSPECT rc-held rc-new" })).tool);
				assert.match(text, /Text of ref rc-new:\ntext of rc-new$/);
				assert.doesNotMatch(text, /Text of ref rc-held/);
			});

			test("a cold worker gets every ref its task names", async () => {
				const text = prompt((await fork({ task: "STUB_INSPECT rc-held", model: "prov/cheap" })).tool);
				assert.match(text, /Text of ref rc-held:\ntext of rc-held$/);
			});

			test("fork_resume and fork_steer get the refs their task or message names", async () => {
				const { tools, sent, appended, ctx } = await fork({ task: "STUB_REPORT", name: "again", model: "prov/cheap" });
				sent.length = 0;
				await tools.fork_resume.execute("r", { name: "again", task: "STUB_INSPECT rc-held" }, undefined, undefined, ctx);
				await eventually(() => sent.length > 0);
				assert.match(JSON.parse((appended.at(-1)![1] as { text: string }).text.replace(/^echo: /, "")).prompt, /Text of ref rc-held:\ntext of rc-held$/);
				const live = await start({ task: "STUB_STEER", name: "steer" });
				await live.tools.fork_steer.execute("s", { name: "steer", message: "look at rc-new" }, undefined, undefined, live.ctx);
				await eventually(() => live.sent.length > 0);
				assert.match(JSON.stringify(live.appended), /steered: look at rc-new\\n\\nText of ref rc-new:\\ntext of rc-new/);
			});
		});

		test("fork_steer reaches a live background fork, also while it is still starting, and an unknown name lists the live forks", async () => {
			const { tools, sent, appended, ctx } = await start({ task: "STUB_STEER", name: "steer" });
			await assert.rejects(tools.fork_steer.execute("s", { name: "nope", message: "m" }), /no live background fork nope\. Live forks: .*steer/);
			assert.match((await tools.fork_steer.execute("s", { name: "steer", message: "look at b" }, undefined, undefined, ctx)).content[0].text, /^(steered fork steer|held the message for fork steer until it starts\.)$/);
			await eventually(() => sent.length > 0);
			assert.match(sent[0][0].content, /^\[fork steer done\]/);
			assert.match(JSON.stringify(appended), /steered: look at b/);
		});

		test("a fork that the session's end stopped keeps its session, and fork_resume continues it", async () => {
			const modes = path.join(agentDir, "stopped-modes.log");
			try {
				process.env.STUB_MODES = modes;
				const { tools, sent, appended, background, ctx } = await start({ task: "STUB_STEER", name: "cut" });
				const run = () => registryOf().all().find((candidate) => candidate.name === "cut");
				await childStarted(modes, run()!.id);
				await background.shutdown();
				assert.equal(run()?.state, "lost");
				assert.equal(fs.existsSync(path.join(run()!.files!, "seed.jsonl")), true);
				await assert.rejects(tools.fork_resume.execute("r", { name: "nope" }, undefined, undefined, ctx), /no lost fork nope to resume\. Resumable: .*cut/);
				const [resumedAt, firstStartedAt] = [Date.now(), run()!.startedAt];
				assert.equal((await tools.fork_resume.execute("r", { name: "cut" }, undefined, undefined, ctx)).content[0].text, "resumed fork cut (background)");
				assert.deepEqual([run()!.startedAt >= resumedAt, run()!.firstStartedAt], [true, firstStartedAt], "a resumed fork's time starts again, and its billing at its first start");
				await eventually(() => sent.length > 0);
				assert.equal(run()?.id, registryOf().all().filter((candidate) => candidate.name === "cut").at(-1)?.id);
				assert.match(JSON.stringify(appended), /echo: Your session stopped before you finished/);
				await eventually(() => fs.existsSync(path.join(run()!.files!, "finished")));
				assert.equal(fs.existsSync(path.join(run()!.files!, "finished")), true);
			} finally {
				delete process.env.STUB_MODES;
			}
		});

		test("a reload resumes the forks it ended once, however often the session starts", async () => {
			const modes = path.join(agentDir, "reload-modes.log");
			try {
				process.env.STUB_MODES = modes;
				process.env.STUB_STOP_WAIT_MS = "600000";
				const { background, ctx, handlers, begin } = await start({ task: "STUB_HANG", name: "cut" });
				const run = () => registryOf().all().find((candidate) => candidate.name === "cut")!;
				await childStarted(modes, run().id);
				await background.shutdown();
				registryOf().update(run().id, { endedBy: "reload" });
				reopen();
				await Promise.all([handlers.session_start({ reason: "reload" }, ctx), handlers.session_start({ reason: "reload" }, ctx)]);
				assert.deepEqual([run().state, ((await handlers.before_agent_start({ messageType: "custom", message: { customType: "reload", content: "Reload finished." } }, ctx)) as any)?.message.content], ["lost", "resumed forks: cut"], "the first run, not the session start, resumes it");
				await childStarted(modes, run().id, "resume");
				await begin({ reason: "reload" }, ctx);
				assert.deepEqual(fs.readFileSync(modes, "utf8").trim().split("\n"), [`${run().id} warm`, `${run().id} resume`]);
				assert.equal(run().state, "running");
				assert.equal(run().autoResumes, 1);
				await background.shutdown();
			} finally {
				delete process.env.STUB_MODES;
			}
		});

		test("a reload resumes the forks it ended on the next turn of a run that began before the session started", async () => {
			const modes = path.join(agentDir, "early-run-modes.log");
			try {
				process.env.STUB_MODES = modes;
				process.env.STUB_STOP_WAIT_MS = "600000";
				const { background, ctx, handlers, sent } = await start({ task: "STUB_HANG", name: "cut" });
				const run = () => registryOf().all().find((candidate) => candidate.name === "cut")!;
				await childStarted(modes, run().id);
				await background.shutdown();
				registryOf().update(run().id, { endedBy: "reload" });
				reopen();
				assert.equal(await handlers.before_agent_start({ messageType: "custom", message: { customType: "pi-context-results", content: "digest" } }, ctx), undefined);
				await handlers.session_start({ reason: "reload" }, ctx);
				await handlers.turn_start({ type: "turn_start", turnIndex: 1, timestamp: Date.now() }, ctx);
				await childStarted(modes, run().id, "resume");
				assert.ok(sent.some(([message]) => message.content === "resumed forks: cut"));
				assert.equal(run().state, "running");
				await background.shutdown();
			} finally {
				delete process.env.STUB_MODES;
			}
		});

		test("a queued fork resumes across reloads without counting toward the automatic resume limit", async () => {
			const modes = path.join(agentDir, "queued-modes.log");
			try {
				process.env.STUB_MODES = modes;
				const { background, ctx, begin } = await start({ task: "STUB_HANG", name: "wait" });
				const run = () => registryOf().all().find((candidate) => candidate.name === "wait")!;
				await childStarted(modes, run().id);
				for (let round = 1; round <= 2; round++) {
					await background.shutdown();
					registryOf().update(run().id, { queued: { message: "STUB_HANG", resume: true, mode: "resume" }, autoResumes: AUTO_RESUME_LIMIT - 1 });
					reopen();
					await begin({ reason: "reload" }, ctx);
					await eventually(() => fs.readFileSync(modes, "utf8").split("\n").filter((line) => line === `${run().id} resume`).length === round);
					assert.equal(run().autoResumes, AUTO_RESUME_LIMIT - 1);
				}
				assert.equal(run().state, "running");
				await background.shutdown();
			} finally {
				delete process.env.STUB_MODES;
			}
		});

		test("a restart or crash resumes a lost fork until it has been resumed the limit of times without a reply", async () => {
			const modes = path.join(agentDir, "restart-modes.log");
			try {
				process.env.STUB_MODES = modes;
				// The resume prompt has no STUB_HANG, so the stub must wait on it or the resumed fork ends with a reply and not as lost.
				process.env.STUB_STOP_WAIT_MS = "600000";
				const { sent, background, ctx, begin } = await start({ task: "STUB_HANG", name: "cut" });
				const run = () => registryOf().all().find((candidate) => candidate.name === "cut")!;
				await childStarted(modes, run().id);
				await background.shutdown();
				reopen();
				await begin({ reason: "startup" }, ctx);
				await childStarted(modes, run().id, "resume");
				await new Promise((resolve) => setTimeout(resolve, 700)); // a loaded machine lets a fork that is not held reply before the shutdown
				await background.shutdown();
				registryOf().update(run().id, { autoResumes: AUTO_RESUME_LIMIT });
				reopen();
				await begin({ reason: "startup" }, ctx);
				assert.equal(run().state, "lost");
				assert.deepEqual(sent.map(([message]) => message.content), ["resumed forks: cut"]);
			} finally {
				delete process.env.STUB_MODES;
			}
		});

		test("fork_resume with role writer on a running fork names the queue and steer options", async () => {
			const modes = path.join(agentDir, "writer-running-modes.log");
			try {
				process.env.STUB_MODES = modes;
				const { tools, ctx, background } = await start({ task: "STUB_HANG", name: "busy" });
				await assert.rejects(tools.fork_resume.execute("r", { name: "busy", task: "x", role: "writer" }, undefined, undefined, ctx), /fork busy is running.*Omit role.*queue.*fork_steer/);
				await background.shutdown();
			} finally {
				delete process.env.STUB_MODES;
			}
		});

		test("a resume of the session resumes a lost fork, but not one another live pi process still runs", async () => {
			const modes = path.join(agentDir, "resume-modes.log");
			try {
				process.env.STUB_MODES = modes;
				// The resume prompt has no STUB_HANG, so a stub that replies at once ends the resumed fork before the assertions and reports it.
				process.env.STUB_STOP_WAIT_MS = "600000";
				const { tools, sent, background, ctx, begin } = await start({ task: "STUB_HANG", name: "cut" });
				const run = () => registryOf().all().find((candidate) => candidate.name === "cut")!;
				await childStarted(modes, run().id);
				assert.equal(run().pid, process.pid);
				await background.shutdown();
				registryOf().update(run().id, { pid: process.ppid, pidStart: processStart(process.ppid) });
				reopen();
				await begin({ reason: "resume" }, ctx);
				assert.equal(run().state, "lost");
				await assert.rejects(tools.fork_resume.execute("r", { name: "cut" }, undefined, undefined, ctx), new RegExp(`fork cut is running in pid ${process.ppid}`));
				registryOf().update(run().id, { pid: process.pid, pidStart: processStart(process.pid) });
				reopen();
				await begin({ reason: "resume" }, ctx);
				await childStarted(modes, run().id, "resume");
				assert.deepEqual(sent.map(([message]) => message.content), ["resumed forks: cut"]);
				await background.shutdown();
			} finally {
				delete process.env.STUB_MODES;
			}
		});

		test("a reload does not resume a fork that an earlier new or forked session start found lost", async () => {
			for (const reason of ["new", "fork"]) {
				const { background, ctx, begin } = await start({ task: "STUB_HANG", name: `cut-${reason}` });
				const run = () => registryOf().all().find((candidate) => candidate.name === `cut-${reason}`)!;
				await background.shutdown();
				reopen();
				await begin({ reason }, ctx);
				registryOf().restore(registryOf().all());
				await begin({ reason: "reload" }, ctx);
				assert.equal(run().state, "lost");
			}
		});

		test("a lost fork that cannot resume is named, so fork_resume can continue it", async () => {
			const { sent, background, ctx, begin } = await start({ task: "STUB_HANG", name: "cut" });
			const run = () => registryOf().all().find((candidate) => candidate.name === "cut")!;
			await background.shutdown();
			registryOf().update(run().id, { role: "team" });
			limit(1);
			reopen();
			await begin({ reason: "startup" }, ctx);
			assert.equal(run().state, "lost");
			assert.match(sent.at(-1)![0].content, /^could not resume lost forks: cut \(.+\)\. fork_resume continues each\.$/);
		});

	});
});
