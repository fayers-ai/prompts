import assert from "node:assert/strict";
import { randomUUID } from "node:crypto";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { afterAll, afterEach, beforeAll, beforeEach, describe, test, vi } from "vitest";
import { loadExtension, tempDir, spyFor } from "./helpers.ts";
import { addAsks } from "./work/asks.ts";
import { MAX_LOAD_PER_CORE } from "./pi-context/config/settings-defaults.ts";
import { trackPrefix } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/bridge.ts";
import { isLive, MAIN_TOOLS_WAIT, registryOf } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/registry.ts";
import { user, assistantCalling, agentDir, state, limit, branch, eventually, childStarted, withLongRetention, reopen, start, fork, resetForks } from "./fork-harness.ts";

describe("fork tool", () => {
	beforeEach(resetForks);

	describe("in the background", () => {
		const unhandled: unknown[] = [];
		const onUnhandled = (reason: unknown) => unhandled.push(reason);
		beforeAll(() => void process.on("unhandledRejection", onUnhandled));
		afterAll(() => void process.off("unhandledRejection", onUnhandled));

		describe("a fork that a reload resumed", () => {
			const waitMs = MAIN_TOOLS_WAIT.ms;
			beforeEach(() => void (state.settings = { llmPrompts: { forks: { mcpProxy: true } } }));
			afterEach(() => void (MAIN_TOOLS_WAIT.ms = waitMs));

			let lastSent: any[][] = [];
			const resumeQueued = async (toolRuns: boolean, late?: (ctx: any) => Promise<unknown>, task = "STUB_BRIDGE") => {
				limit(1);
				const { tools, sent, background, ctx, handlers, begin, launch } = await start({ task: "STUB_HANG", name: "holder" });
				await launch({ task, name: "waiting" });
				background.shutdown();
				registryOf().update(registryOf().all().find((run) => run.name === "holder")!.id, { state: "cancelled" });
				const waiting = registryOf().all().find((run) => run.name === "waiting")!;
				registryOf().update(waiting.id, { endedBy: "reload" });
				await handlers.session_shutdown({ reason: "reload" });
				if (toolRuns) await tools.fork_cancel.execute("c", { name: "none" }, undefined, undefined, ctx).catch(() => undefined);
				reopen();
				await begin({ reason: "reload" }, { ...ctx, executeTool: undefined });
				if (late) await late(ctx);
				await eventually(() => sent.some(([message]) => message.content.startsWith("[fork waiting ")));
				lastSent = sent;
				return sent.map(([message]) => message.content).find((content) => content.startsWith("[fork waiting "))!;
			};

			test("starts its own MCP servers when the mcpProxy setting is unset", async () => {
				state.settings = {};
				const digest = await resumeQueued(false, undefined, "STUB_INSPECT");
				assert.match(digest, /"args":\[[^\]]*"--thinking","high"\]/);
				assert.match(digest, /"readMcp":\[\],"section":"semble \(codemode\)"\}/);
			});

			test("keeps the servers section of a bridged first run when it resumes with its own servers", async () => {
				state.settings = {};
				const modes = path.join(agentDir, "bridged-modes.log");
				try {
					process.env.STUB_MODES = modes;
					const { background, ctx, begin } = await start({ task: "STUB_HANG", name: "cut" });
					const run = () => registryOf().all().find((candidate) => candidate.name === "cut")!;
					const handshake = () => JSON.parse(fs.readFileSync(path.join(run().files!, "handshake.json"), "utf8"));
					await childStarted(modes, run().id);
					assert.ok(handshake().bridge);
					await background.shutdown();
					registryOf().update(run().id, { endedBy: "reload" });
					ctx.getSystemPrompt = () => "<mcp_servers>\nsemble (codemode): connected\n</mcp_servers>";
					reopen();
					await begin({ reason: "reload" }, ctx);
					await eventually(() => run().state === "running");
					assert.equal(handshake().bridge, undefined);
					assert.equal(handshake().section, "semble (codemode)");
					const parentChild = process.env.PI_CONTEXT_CHILD;
					process.env.PI_CONTEXT_CHILD = path.join(run().files!, "handshake.json");
					try {
						const sent = await (await loadExtension("pi-context/index")).fire("context_with_system", { messages: [{ role: "system", content: "p", sections: { mcp_servers: "semble (codemode): connected" } }] });
						assert.equal(sent.messages[0].sections.mcp_servers, "semble (codemode)");
					} finally {
						if (parentChild === undefined) delete process.env.PI_CONTEXT_CHILD;
						else process.env.PI_CONTEXT_CHILD = parentChild;
					}
					await background.shutdown();
				} finally {
					delete process.env.STUB_MODES;
				}
			});

			test("keeps the bridge description of its first run when main's prompt changed", async () => {
				const modes = path.join(agentDir, "bridged-modes.log");
				try {
					process.env.STUB_MODES = modes;
					const { background, ctx, begin } = await start({ task: "STUB_HANG", name: "kept" });
					const run = () => registryOf().all().find((candidate) => candidate.name === "kept")!;
					const bridge = () => JSON.parse(fs.readFileSync(path.join(run().files!, "handshake.json"), "utf8")).bridge;
					await childStarted(modes, run().id);
					const { socket: _socket, ...first } = bridge();
					assert.equal(first.section, "semble (codemode)");
					await background.shutdown();
					registryOf().update(run().id, { endedBy: "reload" });
					ctx.getSystemPrompt = () => "no servers section yet";
					reopen();
					await begin({ reason: "reload" }, ctx);
					await childStarted(modes, run().id, "resume");
					const { socket, ...resumed } = bridge();
					assert.deepEqual(resumed, first);
					assert.ok(socket);
					await background.shutdown();
				} finally {
					delete process.env.STUB_MODES;
				}
			});

			test("reaches main's MCP tools once main has run a tool", async () => {
				assert.match(await resumeQueued(true), /echo: ran mcp__semble__search/);
			});

			test("waits for the first tool that main runs, such as work", async () => {
				const late = async (ctx: any) => (await loadExtension("work")).callTool("work", { action: "list" }, ctx).catch(() => undefined);
				assert.match(await resumeQueued(false, late), /echo: ran mcp__semble__search/);
			});

			test("wakes main once to run a tool when it has run none since the reload", async () => {
				MAIN_TOOLS_WAIT.ms = 50;
				await resumeQueued(false);
				const wakes = lastSent.filter(([message, options]) => /fork_list/.test(message.content) && options?.triggerTurn);
				assert.equal(wakes.length, 1);
			});

			test("is told to retry when main runs no tool within the wait", async () => {
				MAIN_TOOLS_WAIT.ms = 50;
				assert.match(await resumeQueued(false), /echo: .*retry/);
			});
		});

		test("a reload restarts a cold worker from its task when it ended before writing its session", async () => {
			const { background, appended, ctx, begin } = await start({ task: "STUB_HANG", name: "fresh", model: "prov/cheap" });
			const run = () => registryOf().all().find((candidate) => candidate.name === "fresh")!;
			await eventually(() => run()?.state === "running");
			await eventually(() => Boolean(run().files && fs.existsSync(path.join(run().files!, "handshake.json"))));
			await background.shutdown();
			fs.rmSync(path.join(run().files!, "session"), { recursive: true, force: true });
			registryOf().update(run().id, { endedBy: "reload", task: "STUB_INSPECT" });
			const before = appended.length;
			reopen();
			await begin({ reason: "reload" }, ctx);
			await eventually(() => appended.slice(before).some(([type]) => type === "result-cap"));
			const seen = JSON.parse(String((appended.slice(before).find(([type]) => type === "result-cap")![1] as { text: string }).text).split("\n")[0].replace(/^echo: /, ""));
			assert.match(seen.prompt, /\nTask: STUB_INSPECT$/);
			assert.equal(seen.env.mode, "cold");
		});

		test("a queued fork that a reload dropped before it started is started by fork_resume", async () => {
			limit(1);
			const { tools, sent, appended, background, launch, ctx } = await start({ task: "STUB_HANG", name: "holder" });
			await launch({ task: "STUB_INSPECT", name: "waiting" });
			background.shutdown();
			const run = () => registryOf().all().find((candidate) => candidate.name === "waiting");
			await eventually(() => run()?.state === "lost");
			assert.deepEqual(run()?.queued, { message: "Task: STUB_INSPECT", resume: false, mode: "warm" });
			const before = JSON.parse(fs.readFileSync(path.join(run()!.files!, "queued-entries.json"), "utf8"));
			assert.deepEqual(before.map((entry: any) => entry.id), ["u1", "a1", "r1", "a2"]);
			branch.push(user("later"), assistantCalling("a3", "c3"));
			const resumedAt = Date.now();
			assert.equal((await tools.fork_resume.execute("r", { name: "waiting" }, undefined, undefined, ctx)).content[0].text, "resumed fork waiting (background)");
			assert.ok(run()!.startedAt >= resumedAt);
			await eventually(() => sent.length > 0);
			assert.match(sent[0][0].content, /^\[fork waiting /);
			const { seed, env } = JSON.parse(String((appended.find(([type, entry]) => type === "result-cap" && (entry as any).ref === run()!.ref)?.[1] as any).text).split("\n")[0].replace(/^echo: /, ""));
			assert.equal(env.mode, "warm");
			assert.deepEqual(seed.slice(1).map((entry: any) => entry.id), before.map((entry: any) => entry.id));
			assert.equal(run()?.queued, undefined);
			branch.length = 4;
		});

		test("fork_resume of a warm fork whose handshake lost its boundary fails and keeps the handshake", async () => {
			const modes = path.join(agentDir, "unbound-modes.log");
			try {
				process.env.STUB_MODES = modes;
				const { tools, background, ctx } = await start({ task: "STUB_STEER", name: "unbound" });
				const run = () => registryOf().all().find((candidate) => candidate.name === "unbound");
				await childStarted(modes, run()!.id);
				await background.shutdown();
				const handshake = path.join(run()!.files!, "handshake.json");
				fs.writeFileSync(handshake, JSON.stringify({ role: "reader", readMcp: [] }));
				await assert.rejects(tools.fork_resume.execute("r", { name: "unbound" }, undefined, undefined, ctx), /did not resume.*without its inherited boundary/);
				assert.deepEqual(JSON.parse(fs.readFileSync(handshake, "utf8")), { role: "reader", readMcp: [] });
			} finally {
				delete process.env.STUB_MODES;
			}
		});

		test("a reader fork waits while the machine load is over the limit", async (t) => {
			const load = spyFor(t, () => vi.spyOn(os, "loadavg").mockImplementation(() => [(MAX_LOAD_PER_CORE + 1) * os.availableParallelism(), 0, 0]));
			const { tool } = await start({ task: "STUB_INSPECT", role: "reader", name: "loadedreader" });
			assert.match(tool.content[0].text, /^queued fork loadedreader .*machine load drops/);
			load.mockRestore();
			await eventually(() => registryOf().all().find((run) => run.name === "loadedreader")?.state !== "running");
		});

		test("a tier fork records its resolved model, and fork_resume reuses it", async () => {
			fs.writeFileSync(path.join(agentDir, "pi-context", "models.json"), JSON.stringify({ cheap: "prov/cheap" }));
			const { tool, tools, appended, ctx } = await start({ task: "STUB_REPORT", name: "tier", model: "cheap:low" });
			assert.match(tool.content[0].text, /^started cold worker tier on cheap:low = prov\/cheap:low \(no shared context\) \(background\)$/);
			await eventually(() => registryOf().all().find((run) => run.name === "tier")?.state === "done");
			assert.equal(registryOf().all().find((run) => run.name === "tier")!.model, "prov/cheap:low");
			const before = appended.length;
			await tools.fork_resume.execute("r", { name: "tier", task: "STUB_INSPECT" }, undefined, undefined, ctx);
			await eventually(() => appended.length > before);
			const seen = JSON.parse((appended.at(-1)![1] as { text: string }).text.replace(/^echo: /, ""));
			assert.deepEqual(seen.args.slice(4, 6), ["--model", "prov/cheap:low"]);
		});

		test("fork_resume with a task continues a finished cold worker on its own session, model and the work ask the work tool resolves", async () => {
			const { tools, sent, appended, ctx, background } = await fork({ task: "STUB_REPORT", name: "again", model: "prov/cheap" });
			background.capacity = { limit: () => 10, resumedAsk: (next, run) => (next.task === "STUB_INSPECT" && run.task === "STUB_REPORT" ? "first-ask" : undefined) };
			sent.length = 0;
			const continued = await tools.fork_resume.execute("r", { name: "again", task: "STUB_INSPECT" }, undefined, undefined, ctx);
			assert.equal(continued.content[0].text, "continued fork again (background)");
			await eventually(() => sent.length > 0);
			const seen = JSON.parse((appended.at(-1)![1] as { text: string }).text.replace(/^echo: /, ""));
			assert.deepEqual(seen.args.slice(0, 4), ["--mode", "rpc", "--session", path.join(registryOf().all().find((run) => run.name === "again")!.files!, "session", "session.jsonl")]);
			assert.deepEqual([seen.args.slice(4, 6), seen.prompt], [["--model", "prov/cheap"], "Task: STUB_INSPECT"]);
			assert.deepEqual([seen.env.mode, registryOf().all().find((run) => run.name === "again")!.work], ["resume", "first-ask"]);
		});

		test("fork_resume with a task continues a finished fork a new session archived", async () => {
			const { tools, ctx } = await fork({ task: "STUB_REPORT", name: "archived", model: "prov/cheap" });
			registryOf().restore(registryOf().all(), () => false);
			const continued = await tools.fork_resume.execute("r", { name: "archived", task: "STUB_INSPECT" }, undefined, undefined, ctx);
			assert.equal(continued.content[0].text, "continued fork archived (background)");
		});

		test("fork_resume without a task continues a cancelled fork that a new session archived, on its own session", async () => {
			const modes = path.join(agentDir, "stopped-modes.log");
			try {
				process.env.STUB_MODES = modes;
				const { tools, ctx } = await start({ task: "STUB_STEER", name: "stopped" });
				const id = registryOf().all().find((candidate) => candidate.name === "stopped")!.id;
				await childStarted(modes, id);
				await tools.fork_cancel.execute("c", { name: "stopped" }, undefined, undefined, ctx);
				await eventually(() => registryOf().get(id)?.state === "cancelled");
				registryOf().restore(registryOf().all(), () => false);
				await assert.rejects(tools.fork_resume.execute("r", { name: "other" }, undefined, undefined, ctx), /Resumable: stopped/);
				assert.equal((await tools.fork_resume.execute("r", { name: "stopped" }, undefined, undefined, ctx)).content[0].text, "resumed fork stopped (background)");
				await childStarted(modes, id, "resume");
			} finally {
				delete process.env.STUB_MODES;
			}
		});

		test("fork_resume without a task continues a fork that a session before a handoff cancelled, only when the session changed within a day", async () => {
			const modes = path.join(agentDir, "handoff-modes.log");
			try {
				process.env.STUB_MODES = modes;
				const { tools, ctx, background } = await start({ task: "STUB_STEER", name: "handed" });
				const run = registryOf().all().find((candidate) => candidate.name === "handed")!;
				await childStarted(modes, run.id);
				await tools.fork_cancel.execute("c", { name: "handed" }, undefined, undefined, ctx);
				await eventually(() => registryOf().get(run.id)?.state === "cancelled");
				const dir = fs.mkdtempSync(path.join(agentDir, "sessions-"));
				const old = path.join(dir, "old.jsonl");
				fs.writeFileSync(old, `${JSON.stringify({ type: "custom", customType: "pi-context-run", data: { ...registryOf().get(run.id) } })}\n`);
				registryOf().restore([]);
				background.sessionFile = path.join(dir, "new.jsonl");
				const stale = Date.now() / 1000 - 2 * 86_400;
				fs.utimesSync(old, stale, stale);
				await assert.rejects(tools.fork_resume.execute("r", { name: "handed" }, undefined, undefined, ctx), /no lost fork handed to resume/);
				fs.utimesSync(old, Date.now() / 1000, Date.now() / 1000);
				assert.equal((await tools.fork_resume.execute("r", { name: "handed" }, undefined, undefined, ctx)).content[0].text, "resumed fork handed (background)");
				await childStarted(modes, run.id, "resume");
			} finally {
				delete process.env.STUB_MODES;
			}
		});

		const holding = (name: string, context: number, lastRequestAt?: number) => {
			const run = registryOf().all().find((candidate) => candidate.name === name)!;
			registryOf().update(run.id, { context, ...(lastRequestAt && { lastRequestAt }) });
			return run;
		};

		test("fork_resume with a task asks a fork over 48K tokens to rewind earlier tasks first", async () => {
			const { tools, sent, appended, ctx } = await fork({ task: "STUB_REPORT", name: "full", model: "prov/cheap" });
			holding("full", 55_000);
			sent.length = 0;
			await tools.fork_resume.execute("r", { name: "full", task: "STUB_INSPECT" }, undefined, undefined, ctx);
			await eventually(() => sent.length > 0);
			const seen = JSON.parse((appended.at(-1)![1] as { text: string }).text.replace(/^echo: /, ""));
			assert.equal(seen.prompt, "Your context is ~55K tokens. Before this task, checkpoint rewind the finished work of earlier tasks into a summary.\nTask: STUB_INSPECT");
		});

		for (const [name, model, tokens, why] of [["huge", "prov/cheap", 160_000, "it holds ~160K tokens, over 60K"], ["hugewarm", undefined, 160_000, "it holds ~160K tokens, over 60K"], ["idle", undefined, 30_000, "its cache expired and it holds ~30K tokens, over 24K"]] as const) test(`fork_resume with a task resumes a ${model ? "cold" : "warm"} fork over ${why.split(" ").at(-1)} cold on a summary of its own session`, async () => {
			const { tools, sent, appended, ctx } = await fork({ task: "STUB_REPORT", name, ...(model && { model }) });
			assert.equal(holding(name, tokens, name === "idle" ? Date.now() - 6 * 60_000 : undefined) && (sent.length = 0, await tools.fork_resume.execute("r", { name, task: "STUB_INSPECT" }, undefined, undefined, ctx)).content[0].text, `continued fork ${name} cold with a summary: ${why} (background)`);
			await eventually(() => sent.length > 0);
			const seen = JSON.parse((appended.at(-1)![1] as { text: string }).text.replace(/^echo: /, ""));
			assert.deepEqual([seen.args.includes("--session"), seen.args[seen.args.indexOf("--model") + 1], seen.prompt], [false, model ?? `prov/${state.leadModel}:high`, "You are read-only. Investigate and report. Do not change files or git state. Memory: append only.\n\nSummary of your earlier tasks. They are finished and their results are already reported. Do not redo them or reply with their results again:\nSUMMARY OF MAIN\n\nYour current task is the one below. Reply with its result only.\n\nTask: STUB_INSPECT"]);
		});

		test("fork_resume with a task on a finished fork that a cold resume is still summarizing queues the task rather than starting it twice", async () => {
			let release = () => {};
			const gated = new Promise<void>((resolve) => (release = resolve));
			const { tools, ctx } = await fork({ task: "STUB_REPORT", name: "racing", model: "prov/cheap" }, undefined, undefined, undefined, undefined, async () => (await gated, "SUMMARY"));
			holding("racing", 160_000);
			const first = tools.fork_resume.execute("r1", { name: "racing", task: "STUB_INSPECT" }, undefined, undefined, ctx);
			const later = tools.fork_resume.execute("r2", { name: "racing", task: "STUB_REPORT" }, undefined, undefined, ctx);
			release();
			const [, second] = await Promise.all([first, later]);
			assert.equal(second.content[0].text, "queued for fork racing (background): STUB_REPORT starts after it replies, at normal priority");
			assert.equal(registryOf().all().find((run) => run.name === "racing")?.next, "STUB_REPORT");
		});

		test("fork_resume with a task on a cold fork returns before the summary is written", async () => {
			let release = () => {};
			const gated = new Promise<void>((resolve) => (release = resolve));
			const { tools, sent, appended, ctx } = await fork({ task: "STUB_REPORT", name: "slow", model: "prov/cheap" }, undefined, undefined, undefined, undefined, async () => (await gated, "LATE SUMMARY"));
			holding("slow", 160_000);
			sent.length = 0;
			const result = await Promise.race([tools.fork_resume.execute("r", { name: "slow", task: "STUB_INSPECT" }, undefined, undefined, ctx), new Promise<undefined>((resolve) => setTimeout(resolve, 1_000))]);
			assert.equal(result?.content[0].text, "continued fork slow cold with a summary: it holds ~160K tokens, over 60K (background)");
			release();
			await eventually(() => sent.length > 0);
			assert.match(JSON.parse((appended.at(-1)![1] as { text: string }).text.replace(/^echo: /, "")).prompt, /LATE SUMMARY[\s\S]*Task: STUB_INSPECT/);
		});

		test("fork_resume with a task on a running fork queues it, lists it, and starts it after the fork replies, on its work ask", async () => {
			const gate = path.join(agentDir, `gate-queue-${randomUUID()}`); const workCwd = addAsks(agentDir, tempDir("work-asks"), ["first-ask", "next-ask"]);
			const { tools, appended, ctx } = await start({ task: `STUB_GATE:${gate}`, name: "busy", model: "prov/cheap", work: "first-ask" }, workCwd);
			await eventually(() => registryOf().all().some((run) => run.name === "busy" && isLive(run) && run.work === "first-ask"));
			const queued = await tools.fork_resume.execute("r", { name: "busy", task: "STUB_INSPECT", work: "next-ask" }, undefined, undefined, ctx);
			assert.equal(queued.content[0].text, "queued for fork busy (background): STUB_INSPECT starts after it replies, at normal priority");
			assert.equal(registryOf().all().find((run) => run.name === "busy")?.next, "STUB_INSPECT");
			fs.writeFileSync(gate, "");
			await eventually(() => registryOf().all().some((run) => run.name === "busy" && run.task === "STUB_INSPECT" && run.work === "next-ask"));
			await eventually(() => appended.some(([, entry]) => /"prompt":"Task: STUB_INSPECT"/.test((entry as { text?: string }).text ?? "")));
			assert.equal(registryOf().all().find((run) => run.name === "busy")?.next, undefined);
			assert.ok(appended.some(([, entry]) => /"prompt":"Task: STUB_INSPECT"/.test((entry as { text?: string }).text ?? "")));
		});

		test("a queued task stays queued when the fork ends blocked, and the result says so", async () => {
			const gate = path.join(agentDir, `gate-blocked-${randomUUID()}`);
			const { tools, ctx } = await start({ task: `STUB_GATE:${gate} STUB_REPLY:{"outcome":"blocked-on-user","ref":""}`, name: "stuck", model: "prov/cheap" });
			await eventually(() => registryOf().all().some((run) => run.name === "stuck" && isLive(run)));
			await tools.fork_resume.execute("r", { name: "stuck", task: "STUB_INSPECT" }, undefined, undefined, ctx);
			fs.writeFileSync(gate, "");
			await eventually(() => registryOf().all().find((run) => run.name === "stuck")?.state === "blocked");
			const run = registryOf().all().find((candidate) => candidate.name === "stuck");
			assert.deepEqual([run?.next, /queued task kept: STUB_INSPECT/.test(run?.unread ?? "")], ["STUB_INSPECT", true]);
			assert.deepEqual([(await tools.fork_cancel.execute("c", { name: "stuck" }, undefined, undefined, ctx)).content[0].text, registryOf().all().find((candidate) => candidate.name === "stuck")?.next], ["dropped the queued task of fork stuck: STUB_INSPECT", undefined]);
		});

		test("a queued task starts cold on a summary when the fork ends over 150K tokens", async () => {
			const gate = path.join(agentDir, `gate-full-${randomUUID()}`);
			const { tools, ctx, appended } = await start({ task: `STUB_GATE:${gate} STUB_CACHE_READ:160000`, name: "full", model: "prov/cheap" });
			await eventually(() => registryOf().all().some((run) => run.name === "full" && isLive(run)));
			await tools.fork_resume.execute("r", { name: "full", task: "STUB_INSPECT" }, undefined, undefined, ctx);
			fs.writeFileSync(gate, "");
			await eventually(() => appended.some(([, entry]) => /"prompt":"[^"]*Summary of your earlier tasks\. They are finished/.test((entry as { text?: string }).text ?? "")));
			const run = registryOf().all().find((candidate) => candidate.name === "full");
			assert.deepEqual([run?.next, run?.task], [undefined, "STUB_INSPECT"]);
		});

		test("a second fork_resume task on a running fork is rejected and names the queued one", async () => {
			const { tools, ctx } = await start({ task: "STUB_HANG", name: "twice", model: "prov/cheap" });
			await eventually(() => registryOf().all().some((run) => run.name === "twice" && isLive(run)));
			await tools.fork_resume.execute("r", { name: "twice", task: "STUB_INSPECT" }, undefined, undefined, ctx);
			await assert.rejects(tools.fork_resume.execute("r", { name: "twice", task: "other" }, undefined, undefined, ctx), /already queued for fork twice: STUB_INSPECT.*fork_cancel on the queued task first.*cold reviewer for a different task with fork and agent or model/);
			assert.equal(registryOf().all().find((run) => run.name === "twice")?.next, "STUB_INSPECT");
			await tools.fork_cancel.execute("c", { name: "twice" }, undefined, undefined, ctx);
			await tools.fork_cancel.execute("c", { name: "twice" }, undefined, undefined, ctx);
		});

		test("fork_cancel drops a queued task before it stops the fork", async () => {
			const { tools, ctx } = await start({ task: "STUB_HANG", name: "hung", model: "prov/cheap" });
			await eventually(() => registryOf().all().some((run) => run.name === "hung" && isLive(run)));
			await tools.fork_resume.execute("r", { name: "hung", task: "STUB_INSPECT" }, undefined, undefined, ctx);
			const dropped = await tools.fork_cancel.execute("c", { name: "hung" }, undefined, undefined, ctx);
			assert.equal(dropped.content[0].text, "dropped the queued task of fork hung: STUB_INSPECT");
			assert.equal(registryOf().all().find((run) => run.name === "hung")?.state, "running");
			assert.equal(registryOf().all().find((run) => run.name === "hung")?.next, undefined);
			assert.match((await tools.fork_cancel.execute("c", { name: "hung" }, undefined, undefined, ctx)).content[0].text, /^cancelled fork hung/);
		});

		test("fork_steer on a finished fork continues it with the message", async () => {
			const { tools, appended, background, ctx } = await start({ task: "STUB_REPORT", name: "done", model: "prov/cheap" });
			ctx.isIdle = () => false;
			await eventually(() => registryOf().all().find((run) => run.name === "done")?.state === "done");
			const steered = await tools.fork_steer.execute("s", { name: "done", message: "STUB_INSPECT" }, undefined, undefined, ctx);
			assert.equal(steered.content[0].text, "continued fork done (background)");
			await eventually(() => registryOf().all().find((run) => run.name === "done")?.state === "failed");
			assert.equal(JSON.parse((appended.at(-1)![1] as { text: string }).text.replace(/^echo: /, "")).prompt, "Task: STUB_INSPECT");
			assert.equal(background.digestMessage()?.content?.match(/^\[fork done /gm)?.length, 2);
		});

		test("a warm fork gets main's latest prefix, and fork_resume with a task keeps the one it started with", async () => {
			const track = (payload: unknown) => {
				let handler: any;
				trackPrefix({ on: (_event: string, listener: unknown) => (handler = listener) } as any);
				handler({ payload });
			};
			track({ system: "first", tools: [{ name: "read" }] });
			const { tool, tools, sent, appended, ctx } = await fork({ task: "STUB_INSPECT", name: "kept" });
			assert.deepEqual(JSON.parse(tool.content[0].text.split("\n")[0].replace(/^echo: /, "")).leadPrefix, { system: "first", tools: [{ name: "read" }] });
			track({ system: "later", tools: [{ name: "read" }] });
			await tools.fork_resume.execute("r", { name: "kept", task: "STUB_INSPECT" }, undefined, undefined, ctx);
			await eventually(() => sent.length > 0);
			assert.equal(JSON.parse((appended.at(-1)![1] as { text: string }).text.replace(/^echo: /, "")).leadPrefix.system, "first");
		});

		test("a new fork names every finished fork of the same role and directory whose cache is still warm", async () => {
			await fork({ task: "STUB_REPORT", name: "warm" });
			await fork({ task: "STUB_REPORT", name: "warmer" });
			const { tool } = await start({ task: "STUB_REPORT", name: "next" });
			assert.match(tool.content[0].text, /^started fork next \(background\)\nfork warmer: 216 ctx, cache \d+m left\nfork warm: 216 ctx, cache \d+m left\nfork_resume\(\{name, task\}\) is cheaper than a fresh fork$/);
		});

		test("the warm-fork hint leaves out a fork over 150K tokens", async () => {
			await fork({ task: "STUB_REPORT", name: "warm" });
			await fork({ task: "STUB_REPORT", name: "huge" });
			holding("huge", 160_000);
			state.mainContext = 140_000;
			const { tool } = await start({ task: "STUB_REPORT", name: "dearcold", model: "prov/dear" });
			assert.match(tool.content[0].text, /\(background\)\nfork warm: 216 ctx, cache \d+m left\nfork_resume/);
		});

		test("the warm-fork hint stays silent when a fresh fork reads less cached context than the finished fork holds", async () => {
			await fork({ task: "STUB_REPORT", name: "big" });
			state.mainContext = 100;
			const { tool } = await start({ task: "STUB_REPORT", name: "next" });
			assert.equal(tool.content[0].text, "started fork next (background)");
		});

		test("the warm-fork hint prices a cold start at the selected model's rates", async () => {
			await fork({ task: "STUB_REPORT", name: "lead" });
			const cheap = await start({ task: "STUB_REPORT", name: "cheapcold", model: "prov/cheap" });
			assert.match(cheap.tool.content[0].text, /^started cold worker cheapcold on prov\/cheap \(no shared context\) \(background\)$/);
			const dear = await start({ task: "STUB_REPORT", name: "dearcold", model: "prov/dear" });
			assert.match(dear.tool.content[0].text, /\nfork lead: 216 ctx, cache \d+m left\n/);
		});

		test("the warm-fork hint prices a finished cold worker at its own model's rates", async () => {
			await fork({ task: "STUB_REPORT", name: "dearrun", model: "prov/dear" });
			const { tool } = await start({ task: "STUB_REPORT", name: "next" });
			assert.equal(tool.content[0].text, "started fork next (background)");
		});

		test("the warm-fork hint prices a finished warm fork at the model it saved, not the lead's current one", async () => {
			state.leadModel = "dear";
			await fork({ task: "STUB_REPORT", name: "saved" });
			state.leadModel = "mod";
			const { tool } = await start({ task: "STUB_REPORT", name: "next" });
			assert.equal(tool.content[0].text, "started fork next (background)");
		});

		test("the warm-fork hint skips a name whose latest finished fork, the one fork_resume picks, has a cold cache", async () => {
			await fork({ task: "STUB_REPORT", name: "dup" });
			await fork({ task: "STUB_REPORT", name: "dup" });
			registryOf().update(registryOf().all().filter((run) => run.name === "dup").at(-1)!.id, { lastRequestAt: 0 });
			const { tool } = await start({ task: "STUB_REPORT", name: "next" });
			assert.equal(tool.content[0].text, "started fork next (background)");
		});

		test("the warm-fork hint counts a reader's five minute cache when main's cache lives an hour", async () => {
			await withLongRetention(() => fork({ task: "STUB_REPORT", name: "aged" }));
			registryOf().update(registryOf().all().find((run) => run.name === "aged")!.id, { lastRequestAt: Date.now() - 6 * 60_000 });
			const { tool } = await withLongRetention(() => start({ task: "STUB_REPORT", name: "next" }));
			assert.equal(tool.content[0].text, "started fork next (background)");
		});
	});
});
