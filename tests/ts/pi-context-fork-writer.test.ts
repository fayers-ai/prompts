import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { execFileSync } from "node:child_process";
import { afterAll, beforeAll, beforeEach, describe, test, vi } from "vitest";
import { tempDir, useEnv, spyFor } from "./helpers.ts";
import { MAX_LOAD_PER_CORE, WARM_FORK_MAX_TOKENS } from "./pi-context/config/settings-defaults.ts";
import { isLive, MEMBERS_FILE, registryOf, type Run } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/registry.ts";
import { WORKSPACE_PROVIDER, type WorkspaceProvider } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/merge.ts";
import { markRestart } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/start-reason.ts";
import { Background, registerBackgroundHooks } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/background.ts";
import { type Summarize } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/fork.ts";
import { agentDir, state, forkDirs, eventually, withLongRetention, settle, reopen, start, fork, resetForks } from "./fork-harness.ts";

describe("fork tool", () => {
	beforeEach(resetForks);

	describe("as a writer", () => {
		const git = (cwd: string, ...args: string[]) => execFileSync("git", args, { cwd, encoding: "utf8" }).trim();
		useEnv({ PI_CONTEXT_TEST_CMD: "true" });

		const primary = fs.realpathSync(tempDir("pi-context-primary"));
		const repo = path.join(primary, "lead");
		afterAll(() => fs.rmSync(primary, { recursive: true }));

		beforeAll(() => {
			git(primary, "init", "-b", "main");
			git(primary, "config", "user.email", "t@example.com");
			git(primary, "config", "user.name", "t");
			git(primary, "commit", "--allow-empty", "-m", "start");
			git(primary, "worktree", "add", "-q", "-b", "lead", repo);
		});

		test("makes its own worktree when the session is a primary checkout and no target is given", async () => {
			const { tool, appended } = await fork({ task: "STUB_WRITE", role: "writer", name: "primary" }, primary);
			const handshake = JSON.parse((appended[0][1] as { text: string }).text.split("\n")[1]);
			assert.ok(handshake.worktree.startsWith(path.join(agentDir, "pi-context", "worktrees")));
			assert.match(tool.details.digest, /\[merge: landed [0-9a-f]{9}\]/);
			assert.equal(git(primary, "log", "-1", "--format=%s", "main"), "write");
		});

		describe("as a team", () => {
			const root = fs.realpathSync(tempDir("pi-context-team"));
			const lead = path.join(root, "lead");
			const handshake = path.join(root, "team-handshake.json");
			afterAll(() => fs.rmSync(root, { recursive: true }));
			beforeAll(() => {
				git(root, "init", "-b", "main");
				git(root, "config", "user.email", "t@example.com");
				git(root, "config", "user.name", "t");
				git(root, "commit", "--allow-empty", "-m", "start");
				git(root, "worktree", "add", "-q", "-b", "lead", lead);
				fs.writeFileSync(handshake, JSON.stringify({ role: "team" }));
			});
			useEnv(() => ({ PI_CONTEXT_CHILD: handshake, PI_CONTEXT_ROLE: "team", PI_CONTEXT_WORKTREE: lead, PI_SUBAGENT_PARENT_SESSION: "main-session" }));

			test("a writer member defaults to the team's worktree, not the directory the team's process started in, and may not work outside it, and sends its permission asks to main", async () => {
				const { tool } = await fork({ task: "STUB_INSPECT", role: "writer", name: "mate" }, root);
				const seen = JSON.parse(tool.content[0].text.split("\n")[0].replace(/^echo: /, ""));
				assert.equal(seen.handshake.repo, lead);
				assert.equal(seen.env.permissionParent, "main-session");
				const outside = await start({ task: "STUB_INSPECT", role: "writer", name: "stray", target: root }, root);
				assert.match(outside.tool.message, /outside the team's worktree .* only with branch/);
				assert.equal(git(root, "branch", "--list", "fork/stray"), "");
			});

			test("a team's first writer member starts while the machine load is over the limit, so the team is never stuck", async (t) => {
				spyFor(t, () => vi.spyOn(os, "loadavg").mockImplementation(() => [(MAX_LOAD_PER_CORE + 1) * os.availableParallelism(), 0, 0]));
				const { tool, appended, sent } = await start({ task: "STUB_WRITE", role: "writer", name: "loaded" }, root);
				assert.match(tool.content[0].text, /^started fork loaded/);
				await settle(tool, appended, sent);
			});

			test("writers forked together from one commit each land on the team's branch, even though the first landing moved it", async () => {
				const before = git(lead, "rev-parse", "HEAD");
				const started = await Promise.all(["w1", "w2"].map((name) => start({ task: "STUB_WRITE", role: "writer", name }, root)));
				const landed = await Promise.all(started.map(({ tool, appended, sent }) => settle(tool, appended, sent)));
				for (const { tool } of started) if (tool instanceof Error) throw tool;
				for (const { details } of landed) assert.match(details.unread, /\[merge: landed [0-9a-f]{9}\]/);
				assert.equal(git(lead, "rev-list", "--count", `${before}..HEAD`), "2");
			});

			test("a team's writer with its own branch and base may work in another checkout, on that branch", async () => {
				const leadHead = git(lead, "rev-parse", "HEAD");
				const { tool } = await fork({ task: "STUB_WRITE", role: "writer", name: "pusher", target: root, branch: "feature/x", base: "main" }, root);
				assert.match(tool.details.digest, /\[merge: kept worktree: was not pushed\]/);
				assert.equal(git(root, "log", "-1", "--format=%s", "feature/x"), "write");
				assert.equal(git(root, "rev-parse", "feature/x~1"), git(root, "rev-parse", "main"));
				assert.equal(git(lead, "rev-parse", "HEAD"), leadHead);
			});

			test("a team's writer with its own branch and no target starts that branch from the team's worktree", async () => {
				const leadHead = git(lead, "rev-parse", "HEAD");
				const { tool } = await fork({ task: "STUB_WRITE", role: "writer", name: "brancher", branch: "feature/y" }, root);
				assert.match(tool.details.digest, /\[merge: kept worktree: was not pushed\]/);
				assert.equal(git(root, "rev-parse", "feature/y~1"), leadHead);
				assert.equal(git(lead, "rev-parse", "HEAD"), leadHead);
			});

			test("fork_resume with a task keeps a no-branch team writer on the branch it had once its name is free again", async () => {
				git(root, "branch", "fork/keeper", git(root, "commit-tree", "lead^{tree}", "-p", "lead", "-m", "other"));
				const { tools, ctx } = await start({ task: "STUB_WRITE", role: "writer", name: "keeper" }, root);
				const run = () => registryOf().all().find((candidate) => candidate.name === "keeper")!;
				await eventually(() => !isLive(run()));
				const had = run().tree!.branch;
				assert.notEqual(had, "fork/keeper");
				git(root, "branch", "-D", "fork/keeper");
				await tools.fork_resume.execute("r", { name: "keeper", task: "STUB_WRITE" }, undefined, undefined, ctx);
				await eventually(() => isLive(run()) || run().state !== "done");
				await eventually(() => !isLive(run()));
				assert.equal(run().tree!.branch, had);
			});

			test("fork_resume does not reuse a no-branch writer's branch that exists on the push remote", async () => {
				git(root, "branch", "fork/pushed", git(root, "commit-tree", "lead^{tree}", "-p", "lead", "-m", "other"));
				const { tools, ctx } = await start({ task: "STUB_WRITE", role: "writer", name: "pushed" }, root);
				const run = () => registryOf().all().find((candidate) => candidate.name === "pushed")!;
				await eventually(() => !isLive(run()));
				const had = run().tree!.branch;
				git(root, "branch", "-D", "fork/pushed");
				git(root, "update-ref", `refs/remotes/origin/${had}`, "lead");
				await tools.fork_resume.execute("r", { name: "pushed", task: "STUB_WRITE" }, undefined, undefined, ctx);
				await eventually(() => !isLive(run()));
				assert.notEqual(run().tree!.branch, had);
			});

			test("fork_resume does not reuse a no-branch writer's branch that the push remote holds but has no local ref", async () => {
				git(root, "branch", "fork/remoteonly", git(root, "commit-tree", "lead^{tree}", "-p", "lead", "-m", "other"));
				const { tools, ctx } = await start({ task: "STUB_WRITE", role: "writer", name: "remoteonly" }, root);
				const run = () => registryOf().all().find((candidate) => candidate.name === "remoteonly")!;
				await eventually(() => !isLive(run()));
				const had = run().tree!.branch;
				git(root, "branch", "-D", "fork/remoteonly");
				const bare = fs.mkdtempSync(path.join(agentDir, "bare-"));
				git(bare, "init", "-q", "--bare");
				git(root, "push", "-q", bare, `lead:refs/heads/${had}`);
				git(root, "remote", "add", "origin", bare);
				await tools.fork_resume.execute("r", { name: "remoteonly", task: "STUB_WRITE" }, undefined, undefined, ctx);
				await eventually(() => !isLive(run()));
				assert.notEqual(run().tree!.branch, had);
				git(root, "remote", "remove", "origin");
			});

			test("fork_resume with the branch a kept worktree already holds continues in place", async () => {
				const { tools, ctx } = await start({ task: "STUB_WRITE", role: "writer", name: "inplace", branch: "feature/inplace" }, root);
				const run = () => registryOf().all().find((candidate) => candidate.name === "inplace")!;
				await eventually(() => !isLive(run()));
				const path0 = run().worktree;
				await tools.fork_resume.execute("r", { name: "inplace", task: "STUB_WRITE", branch: "feature/inplace" }, undefined, undefined, ctx);
				await eventually(() => !isLive(run()));
				assert.equal(run().branch, "feature/inplace");
				assert.equal(run().worktree, path0);
				assert.equal(git(run().worktree!, "log", "-1", "--format=%s"), "write");
			});

			test("a team's writer with base and no branch is refused", async () => {
				const { tool } = await start({ task: "STUB_WRITE", role: "writer", name: "baseonly", base: "main" }, root);
				assert.match(tool.message, /base needs a branch/);
			});

			test("a restarted team resumes its own lost members and not another session's", async () => {
				const { ctx, begin } = await start({ task: "STUB_INSPECT", name: "unused" }, root);
				const files = fs.mkdtempSync(path.join(agentDir, "reload-"));
				const previous = process.env.PI_CONTEXT_RUN_ID;
				process.env.PI_CONTEXT_RUN_ID = "team1";
				const lost = { role: "reader", state: "lost", task: "t", files, startedAt: 1, endedBy: "reload", queued: { message: "again", resume: false } } satisfies Omit<Run, "id" | "name">;
				registryOf().start({ ...lost, id: "mine1", name: "mine" });
				registryOf().start({ ...lost, id: "theirs1", name: "theirs" });
				registryOf().update("theirs1", { owner: "other" });
				try {
					reopen();
					await begin({ reason: "startup" }, ctx);
				} finally {
					if (previous === undefined) delete process.env.PI_CONTEXT_RUN_ID;
					else process.env.PI_CONTEXT_RUN_ID = previous;
				}
				assert.equal(registryOf().get("mine1")?.state, "running");
				assert.equal(registryOf().get("mine1")?.autoResumes, undefined);
				assert.equal(registryOf().get("theirs1")?.state, "lost");
			});

			for (const [reason, restarted, resumedAtStart] of [["startup", false, false], ["resume", false, false], ["startup", true, true], ["reload", false, true]] as const) {
				test(`a ${reason} start${restarted ? " after a restart" : ""} ${resumedAtStart ? "resumes" : "holds"} a lost fork until ${resumedAtStart ? "its session starts" : "the first user message"}`, async () => {
					const { ctx, handlers } = await start({ task: "STUB_INSPECT", name: "unused" }, root);
					const files = fs.mkdtempSync(path.join(agentDir, "held-"));
					const previous = process.env.PI_CONTEXT_RUN_ID;
					process.env.PI_CONTEXT_RUN_ID = "team1";
					registryOf().start({ id: "held1", name: "held", role: "reader", state: "lost", task: "t", files, startedAt: 1, endedBy: "reload", queued: { message: "again", resume: false } });
					const file = path.join(files, "main.jsonl");
					const sessionCtx = { ...(ctx as object), sessionManager: { ...(ctx as { sessionManager: object }).sessionManager, getSessionFile: () => file } };
					try {
						reopen();
						if (restarted) markRestart(file);
						await handlers.session_start({ reason }, sessionCtx);
						await handlers.turn_start({}, sessionCtx);
						assert.equal(registryOf().get("held1")?.state, resumedAtStart ? "running" : "lost");
						await handlers.before_agent_start({ messageType: "user", prompt: "go" }, sessionCtx);
						assert.equal(registryOf().get("held1")?.state, "running");
					} finally {
						if (previous === undefined) delete process.env.PI_CONTEXT_RUN_ID;
						else process.env.PI_CONTEXT_RUN_ID = previous;
					}
				});
			}

			test("a team cannot resume or continue a team", async () => {
				const files = fs.mkdtempSync(path.join(agentDir, "nested-"));
				fs.writeFileSync(path.join(files, "seed.jsonl"), "{}\n");
				registryOf().start({ id: "nested1", name: "nested", role: "team", state: "done", task: "t", files, startedAt: 1 });
				const { tools, ctx } = await start({ task: "STUB_INSPECT", name: "unused" }, root);
				await assert.rejects(tools.fork_resume.execute("c", { name: "nested", task: "again" }, undefined, undefined, ctx), /A team cannot start a team/);
			});

			test("a team's cold member in its worktree starts like any cold worker", async () => {
				const env = { PI_CONTEXT_CHILD: process.env.PI_CONTEXT_CHILD, PI_CONTEXT_ROLE: process.env.PI_CONTEXT_ROLE, PI_CONTEXT_WORKTREE: process.env.PI_CONTEXT_WORKTREE };
				for (const key of Object.keys(env)) delete process.env[key];
				try {
					await start({ task: "STUB_REPORT", name: "coldmain", model: "prov/cheap" }, root);
					await eventually(() => registryOf().all().find((run) => run.name === "coldmain")?.state === "done");
				} finally {
					Object.assign(process.env, env);
				}
				await start({ task: "STUB_REPORT", name: "coldmate", model: "prov/cheap" }, lead);
				await eventually(() => registryOf().all().find((run) => run.name === "coldmate")?.state === "done");
			});

			test("a team's cold writer started outside its worktree lands on the team's branch", async () => {
				const before = git(lead, "rev-parse", "HEAD");
				await start({ task: "STUB_WRITE", role: "writer", name: "coldwriter", model: "prov/cheap" }, root);
				await eventually(() => registryOf().all().find((run) => run.name === "coldwriter")?.state === "done");
				assert.equal(git(lead, "rev-list", "--count", `${before}..HEAD`), "1");
			});
		});

		test("a team gets its own worktree and main's MCP bridge when the mcpProxy setting is false", async () => {
			state.settings = { llmPrompts: { forks: { mcpProxy: false } } };
			const { tool } = await withLongRetention(() => fork({ task: "STUB_INSPECT", role: "team", name: "crew" }, repo));
			const seen = JSON.parse(tool.content[0].text.split("\n")[0].replace(/^echo: /, ""));
			assert.equal(seen.handshake.role, "team");
			assert.match(seen.handshake.worktree, /\/crew$/);
			assert.ok(seen.handshake.bridge.socket);
			assert.ok(seen.args.includes("--no-mcp"));
			assert.equal(path.basename(seen.env.membersFile), MEMBERS_FILE);
			assert.equal(seen.env.cacheRetention, "long");
		});

		test("a writer from a reader that ran in a primary checkout makes its own worktree", async () => {
			await fork({ task: "STUB_REPORT", name: "psrc" }, primary);
			const { tool, appended } = await fork({ task: "STUB_WRITE", role: "writer", name: "pkid", from: "psrc" }, repo);
			const handshake = JSON.parse((appended[0][1] as { text: string }).text.split("\n")[1]);
			assert.ok(handshake.worktree.startsWith(path.join(agentDir, "pi-context", "worktrees")));
			assert.match(JSON.stringify(tool.details), /\[merge: landed [0-9a-f]{9}\]/);
		});

		test("a large writer cancelled while its summary is written makes no worktree", async () => {
			let written!: (summary: string) => void;
			const { tools, ctx } = await start({ task: "STUB_WRITE", role: "writer", name: "bigw" }, repo, undefined, undefined, WARM_FORK_MAX_TOKENS + 1, () => new Promise<string>((resolve) => (written = resolve)));
			await tools.fork_cancel.execute("c", { name: "bigw" }, undefined, undefined, ctx);
			written("LATE");
			await new Promise((resolve) => setTimeout(resolve, 200));
			assert.equal(git(repo, "branch", "--list", "fork/bigw"), "");
		});

		test("a large writer cancelled while its worktree is made leaves no run files", async () => {
			let written!: (summary: string) => void;
			const usage = { input: 1, output: 1, cacheRead: 0, cacheWrite: 0, totalTokens: 2, cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0, total: 0.1 } };
			const summarize: Summarize = (_ctx, _entries, onUsage) => new Promise<string>((resolve) => (written = (text) => (onUsage?.(usage), resolve(text))));
			const runs = path.join(agentDir, "pi-context");
			const before = new Set(fs.readdirSync(runs));
			const { tools, ctx } = await start({ task: "STUB_WRITE", role: "writer", name: "bigfiles", mode: "cold" }, repo, undefined, undefined, undefined, summarize);
			written("LATE");
			await new Promise((resolve) => setImmediate(resolve));
			await tools.fork_cancel.execute("c", { name: "bigfiles" }, undefined, undefined, ctx);
			await new Promise((resolve) => setTimeout(resolve, 500));
			assert.deepEqual(fs.readdirSync(runs).filter((entry) => !before.has(entry) && entry !== "worktrees"), []);
		});

		test("a writer lost during its summary resumes cold from its task on the branch and base it asked for", async () => {
			git(repo, "branch", "summary-base", "main");
			const life = path.join(agentDir, "lostsum.log");
			const hooks: Record<string, (event: any, ctx: any) => any> = {}, saved: { type: string; customType: string; data: unknown }[] = [];
			registerBackgroundHooks({ on: (event: string, handler: any) => (hooks[event] = handler), sendMessage: () => undefined, appendEntry: (customType: string, data: unknown) => saved.push({ type: "custom", customType, data }) } as any, new Background({ on: () => undefined, sendMessage: () => undefined } as any));
			await hooks.session_start({ reason: "startup" }, { cwd: repo, sessionManager: { getEntries: () => saved } });
			const { tools, ctx } = await start({ task: `STUB_STEER STUB_LIFE:${life}`, role: "writer", name: "lostsum", mode: "cold", branch: "summary-branch", base: "summary-base" }, repo, undefined, undefined, undefined, () => new Promise<string>(() => undefined));
			const run = () => registryOf().all().find((candidate) => candidate.name === "lostsum")!;
			await eventually(() => Boolean(run()));
			const session = { ...ctx, sessionManager: { getEntries: () => saved } };
			await hooks.session_shutdown({ reason: "reload" }, session);
			registryOf().restore([]);
			await hooks.session_start({ reason: "reload" }, session);
			assert.equal(run().state, "lost");
			assert.equal(run().worktree, undefined);
			assert.match((await tools.fork_resume.execute("r", { name: "lostsum" }, undefined, undefined, ctx)).content[0].text, /resumed fork lostsum/);
			await eventually(() => fs.existsSync(life));
			assert.equal(git(run().worktree!, "rev-parse", "--abbrev-ref", "HEAD"), "summary-branch");
			assert.equal(git(run().worktree!, "rev-parse", "HEAD"), git(repo, "rev-parse", "summary-base"));
			await tools.fork_cancel.execute("c", { name: "lostsum" }, undefined, undefined, ctx);
		});

		test("fork_resume with a task continues a cancelled writer in its kept worktree, with its session", async () => {
			const life = path.join(agentDir, "life.log");
			const { tools, appended, ctx } = await start({ task: `STUB_STEER STUB_LIFE:${life}`, role: "writer", name: "stopped" }, repo);
			const run = () => registryOf().all().find((candidate) => candidate.name === "stopped")!;
			await eventually(() => fs.existsSync(life));
			const { worktree, files } = run();
			await tools.fork_cancel.execute("c", { name: "stopped" }, undefined, undefined, ctx);
			assert.equal((await tools.fork_resume.execute("r", { name: "stopped", task: `STUB_INSPECT STUB_LIFE:${life}` }, undefined, undefined, ctx)).content[0].text, "continued fork stopped (background)");
			await eventually(() => appended.length > 0);
			const seen = JSON.parse((appended.at(-1)![1] as { text: string }).text.split("\n")[0].replace(/^echo: /, ""));
			assert.equal(seen.handshake.worktree, worktree);
			assert.equal(seen.args[seen.args.indexOf("--session") + 1], path.join(files!, "seed.jsonl"));
			await eventually(() => !isLive(run()));
			assert.equal(fs.readFileSync(life, "utf8"), "prompt\nexit\nprompt\nexit\n");
		});

		test("fork_resume with role writer upgrades a finished reader to a writer in a new worktree, with its session", async () => {
			const { tools, appended, ctx } = await start({ task: "STUB_REPORT", name: "upgrade" }, repo);
			const run = () => registryOf().all().find((candidate) => candidate.name === "upgrade")!;
			await eventually(() => !isLive(run()));
			const { files } = run();
			registryOf().update(run().id, { agent: "reasoner" });
			assert.equal((await tools.fork_resume.execute("r", { name: "upgrade", task: "STUB_INSPECT", role: "writer" }, undefined, undefined, ctx)).content[0].text, "continued fork upgrade (background) as a writer");
			await eventually(() => appended.length > 1);
			const seen = JSON.parse((appended.at(-1)![1] as { text: string }).text.split("\n")[0].replace(/^echo: /, ""));
			assert.equal(seen.handshake.role, "writer");
			assert.equal(seen.handshake.worktree, run().worktree);
			assert.equal(run().branch, "fork/upgrade");
			assert.equal(run().agent, undefined);
			assert.equal(seen.args[seen.args.indexOf("--session") + 1], path.join(files!, "seed.jsonl"));
		});

		test("fork_resume with role writer keeps the branch a reader fork was given", async () => {
			const { tools, ctx } = await start({ task: "STUB_REPORT", name: "upbranch", branch: "feature/up" }, repo);
			const run = () => registryOf().all().find((candidate) => candidate.name === "upbranch")!;
			await eventually(() => !isLive(run()));
			await tools.fork_resume.execute("r", { name: "upbranch", task: "STUB_INSPECT", role: "writer" }, undefined, undefined, ctx);
			await eventually(() => run().branch !== undefined);
			assert.equal(run().branch, "feature/up");
		});

		test("fork_resume with role writer on a writer fork resumes it as a writer", async () => {
			const { tools, ctx } = await start({ task: "STUB_REPORT", role: "writer", name: "samerole" }, repo);
			await eventually(() => !isLive(registryOf().all().find((candidate) => candidate.name === "samerole")!));
			assert.match((await tools.fork_resume.execute("r", { name: "samerole", task: "x", role: "writer" }, undefined, undefined, ctx)).content[0].text, /continued fork samerole/);
			assert.equal(registryOf().all().find((candidate) => candidate.name === "samerole")!.role, "writer");
		});

		test("fork_resume with role writer rejects a fork that is not a reader", async () => {
			const { tools, ctx } = await start({ task: "STUB_REPORT", role: "team", name: "nonreader" }, repo);
			await eventually(() => !isLive(registryOf().all().find((candidate) => candidate.name === "nonreader")!));
			await assert.rejects(tools.fork_resume.execute("r", { name: "nonreader", task: "x", role: "writer" }, undefined, undefined, ctx), /only a reader can become a writer: fork nonreader is a team.*resumes with task and no role.*new fork with target/);
		});

		test("a second fork_resume on a cancelled fork while it stops queues its task instead of starting the fork again", async () => {
			const life = path.join(agentDir, "twice.log");
			const { tools, ctx } = await start({ task: `STUB_STEER STUB_LIFE:${life}`, role: "writer", name: "twice" }, repo);
			await eventually(() => fs.existsSync(life));
			await tools.fork_cancel.execute("c", { name: "twice" }, undefined, undefined, ctx);
			const resumes = await Promise.allSettled(["r1", "r2"].map((id) => tools.fork_resume.execute(id, { name: "twice", task: `STUB_LIFE:${life}` }, undefined, undefined, ctx)));
			assert.deepEqual(
				resumes.map((resume) => resume.status === "fulfilled" && resume.value.content[0].text),
				["continued fork twice (background)", `queued for fork twice (background): STUB_LIFE:${life} starts after it replies, at normal priority`],
			);
			await eventually(() => !isLive(registryOf().all().find((candidate) => candidate.name === "twice")!));
			assert.equal(fs.readFileSync(life, "utf8"), "prompt\nexit\nprompt\nexit\n");
		});

		test("a large writer whose tool call is already aborted registers no run", async () => {
			const { tool } = await start({ task: "STUB_WRITE", role: "writer", name: "bigpre" }, repo, undefined, undefined, WARM_FORK_MAX_TOKENS + 1, undefined, AbortSignal.abort());
			assert.ok(tool instanceof Error);
			assert.equal(registryOf().all().some((run) => run.name === "bigpre"), false);
		});

		test("a from fork whose worktree cannot be made leaves no copied session behind", async () => {
			await fork({ task: "STUB_REPORT", name: "wtsrc" }, repo);
			const runs = () => fs.readdirSync(path.join(agentDir, "pi-context")).sort();
			const before = runs();
			assert.ok((await fork({ task: "x", role: "writer", name: "wtdup", from: "wtsrc", branch: "feature/wtdup", base: "no-such-ref" }, repo)).tool instanceof Error);
			assert.deepEqual(runs(), before);
		});

		test("works in a worktree under the agent directory and lands its commits on the main checkout", async () => {
			const { tool, appended } = await fork({ task: "STUB_WRITE", role: "writer", name: "w" }, repo);
			const handshake = JSON.parse((appended[0][1] as { text: string }).text.split("\n")[1]);
			assert.equal(handshake.role, "writer");
			assert.match((appended[0][1] as { text: string }).text, new RegExp(`Your worktree: ${handshake.worktree}`));
			assert.ok(handshake.worktree.startsWith(path.join(agentDir, "pi-context", "worktrees")));
			assert.match((appended[0][1] as { text: string }).text, new RegExp(`worktreeEnv ${handshake.worktree}$`, "m"));
			assert.match(tool.details.digest, /\[merge: landed [0-9a-f]{9}\]/);
			assert.equal(fs.readFileSync(path.join(repo, fs.readdirSync(repo).find((file) => file.startsWith("written-"))!), "utf8"), "from the fork");
			assert.equal(fs.existsSync(handshake.worktree), false);
		});

		test("does not land the commits of a reply without an OUTCOME line", async () => {
			const before = git(repo, "rev-parse", "HEAD");
			const { tool } = await fork({ task: "STUB_WRITE STUB_NO_OUTCOME", role: "writer", name: "nooutcome" }, repo);
			assert.doesNotMatch(tool.details.digest, /\[merge: landed/);
			assert.equal(git(repo, "rev-parse", "HEAD"), before);
		});

		test("a failed writer's stored result counts the kept branch's unpushed commits", async () => {
			const { appended } = await fork({ task: "STUB_WRITE STUB_NO_OUTCOME", role: "writer", name: "unpushed" }, repo);
			const stored = (appended.find(([type]) => type === "result-cap")?.[1] as { text: string }).text;
			assert.match(stored, /\nbranch fork\/unpushed: 1 commit not on origin\/main or any origin branch: not pushed\]$/m);
		});

		test("with a target lands its commits on the target and leaves the session repo untouched", async () => {
			const other = fs.realpathSync(tempDir("pi-context-target"));
			afterAll(() => fs.rmSync(other, { recursive: true }));
			git(other, "init", "-b", "trunk");
			git(other, "config", "user.email", "t@example.com");
			git(other, "config", "user.name", "t");
			git(other, "commit", "--allow-empty", "-m", "start");
			const before = git(repo, "rev-parse", "HEAD");
			const { tool, appended } = await fork({ task: "STUB_WRITE", role: "writer", name: "elsewhere", target: path.relative(repo, other) }, repo);
			assert.equal(JSON.parse((appended[0][1] as { text: string }).text.split("\n")[1]).repo, other);
			assert.ok((appended[0][1] as { text: string }).text.includes(`Your commits land on fork/elsewhere in ${other} when you finish. Do not name ${other} or other worktrees in commands.`));
			assert.match(tool.details.digest, /\[merge: landed [0-9a-f]{9}\]/);
			assert.equal(git(other, "log", "-1", "--format=%s", "trunk"), "write");
			assert.equal(git(repo, "rev-parse", "HEAD"), before);
			assert.equal(git(repo, "status", "--porcelain"), "");
		});

		test("with a linked worktree as target works in that worktree, keeps its commits on its branch and never removes it", async () => {
			const tree = path.join(fs.realpathSync(tempDir("pi-context-inplace")), "kept");
			git(repo, "worktree", "add", "-q", "-b", "kept-inplace", tree);
			fs.writeFileSync(path.join(tree, "uncommitted.txt"), "mine");
			const before = git(repo, "rev-parse", "HEAD");
			const { tool, appended } = await fork({ task: "STUB_WRITE", role: "writer", name: "inplace", target: tree }, repo);
			const prompt = (appended[0][1] as { text: string }).text;
			assert.equal(JSON.parse(prompt.split("\n")[1]).worktree, tree);
			assert.match(prompt, new RegExp(`${tree} is a linked git worktree, so you have no worktree of your own: write in place there\\.`));
			assert.equal(git(tree, "log", "-1", "--format=%s", "kept-inplace"), "write");
			assert.equal(git(tree, "status", "--porcelain"), "");
			assert.equal(git(repo, "branch", "--list", "fork/inplace"), "");
			assert.equal(git(repo, "rev-parse", "HEAD"), before);
			assert.doesNotMatch(tool.details.digest, /\[merge:/);
			const { tools, ctx } = await start({ task: "STUB_WRITE", role: "writer", name: "again", target: tree }, repo);
			const run = () => registryOf().all().find((candidate) => candidate.name === "again")!;
			await eventually(() => !isLive(run()));
			await tools.fork_resume.execute("r", { name: "again", task: "STUB_WRITE" }, undefined, undefined, ctx);
			await eventually(() => isLive(run()) || run().state !== "done");
			await eventually(() => !isLive(run()));
			assert.equal(git(tree, "log", "--format=%s", "kept-inplace", "-3").split("\n").filter((subject) => subject === "write").length, 3);
			registryOf().update(run().id, { state: "lost" });
			await tools.fork_resume.execute("r2", { name: "again" }, undefined, undefined, ctx);
			await eventually(() => !isLive(run()));
			assert.deepEqual([run().tree, run().worktree], [undefined, tree]);
			assert.equal(git(repo, "branch", "--list", "fork/again"), "");
			assert.equal(fs.existsSync(tree), true);
		});

		test("refuses a second live writer in a linked worktree another writer works in place in", async () => {
			const tree = path.join(fs.realpathSync(tempDir("pi-context-inplace-twice")), "shared");
			git(repo, "worktree", "add", "-q", "-b", "shared-inplace", tree);
			const { tools, ctx } = await start({ task: "STUB_HANG", role: "writer", name: "first", target: tree }, repo);
			const second = await fork({ task: "STUB_WRITE", role: "writer", name: "second", target: tree }, repo);
			assert.match(String(second.tool), /fork first already writes in place in .*shared/);
			assert.equal(git(repo, "branch", "--list", "fork/second"), "");
			await tools.fork_cancel.execute("c", { name: "first" }, undefined, undefined, ctx);
			assert.equal(fs.existsSync(tree), true);
		});

		test("refuses a second live writer in a linked worktree while the first, a cold fork, still writes its summary", async () => {
			const tree = path.join(fs.realpathSync(tempDir("pi-context-inplace-cold")), "shared");
			git(repo, "worktree", "add", "-q", "-b", "shared-cold", tree);
			const { tools, ctx } = await start({ task: "STUB_HANG", role: "writer", name: "coldfirst", target: tree, mode: "cold" }, repo, undefined, undefined, undefined, () => new Promise<string>(() => undefined));
			const second = await fork({ task: "STUB_WRITE", role: "writer", name: "coldsecond", target: tree }, repo);
			assert.match(String(second.tool), /fork coldfirst already writes in place in .*shared/);
			await tools.fork_cancel.execute("c", { name: "coldfirst" }, undefined, undefined, ctx);
			assert.equal(git(repo, "branch", "--list", "fork/coldfirst"), "");
		});

		test("a writer with an unknown tier fails before it creates a worktree", async () => {
			const { tool } = await fork({ task: "STUB_WRITE", role: "writer", name: "badtier", model: "nosuch" }, repo);
			assert.match(String(tool), /unknown model tier nosuch/);
			assert.equal(forkDirs().some((dir) => String(dir).includes("badtier")), false);
		});

		test("a missing target names the sibling directories whose names contain its name", async () => {
			const parent = fs.realpathSync(tempDir("pi-context-guess"));
			afterAll(() => fs.rmSync(parent, { recursive: true }));
			fs.mkdirSync(path.join(parent, "prompts-ci"));
			fs.mkdirSync(path.join(parent, "other"));
			const { tool } = await fork({ task: "STUB_INSPECT", name: "guess", target: path.join(parent, "ci") }, repo);
			assert.match(String(tool), new RegExp(`target ${path.join(parent, "ci")} does not exist\\. Did you mean ${path.join(parent, "prompts-ci")}\\?$`));
		});

		test("a target that was a landed writer's worktree names the fork and its source checkout", async () => {
			const { appended } = await fork({ task: "STUB_WRITE", role: "writer", name: "landed" }, repo);
			const worktree = JSON.parse((appended[0][1] as { text: string }).text.split("\n")[1]).worktree as string;
			assert.equal(fs.existsSync(worktree), false);
			const { tool } = await fork({ task: "STUB_INSPECT", name: "after", target: worktree }, repo);
			assert.match(String(tool), new RegExp(`target ${worktree} does not exist\\. It was the worktree of fork landed, removed once its work landed\\. Use its source checkout ${repo}`));
		});

		test("a writer that switches branch keeps its worktree, with a short digest phrase and the full reason in the stored result", async () => {
			const { tool, appended } = await fork({ task: "STUB_SWITCH", role: "writer", name: "switcher" }, repo);
			assert.match(tool.details.digest, /\[merge: kept worktree: fork switched branch\]/);
			assert.doesNotMatch(tool.details.digest, /worktrees\//);
			const stored = (appended.find(([type]) => type === "result-cap")?.[1] as { text: string }).text;
			assert.match(stored, /escalated: the worktree left fork\/switcher for refs\/heads\/elsewhere\nworktree kept at \S+switcher on branch fork\/switcher/);
		});

		test("a cold writer starts in its worktree and lands through the same queue", async () => {
			const { tool, appended } = await fork({ task: "STUB_WRITE", role: "writer", name: "cold", model: "prov/cheap" }, repo);
			const text = (appended.find(([, entry]) => (entry as { ref: string }).ref === "rc-fork-cold-call-id")![1] as { text: string }).text;
			assert.equal(text.split("\ncwd ")[1], JSON.parse(text.split("\n")[1]).worktree);
			assert.match(tool.details.digest, /\[merge: landed [0-9a-f]{9}\]/);
		});

		test("a reader with a target inside a checkout starts in that directory, not the checkout root", async () => {
			const sub = path.join(repo, "sub");
			fs.mkdirSync(sub, { recursive: true });
			const { tool } = await fork({ task: "STUB_INSPECT", name: "subdir", target: "sub" }, repo);
			assert.equal(JSON.parse(tool.content[0].text.split("\n")[0].replace(/^echo: /, "")).cwd, sub);
		});

		test("with a target that is not a git checkout writes in place there and reports its outcome without landing", async () => {
			const plain = fs.realpathSync(tempDir("pi-context-plain"));
			afterAll(() => fs.rmSync(plain, { recursive: true }));
			const { tool } = await fork({ task: "STUB_INSPECT", role: "writer", name: "plain", target: plain }, repo);
			const seen = JSON.parse(tool.content[0].text.split("\n")[0]);
			assert.equal(seen.cwd, plain);
			assert.deepEqual([seen.handshake.worktree, seen.handshake.repo], [plain, undefined]);
			assert.match(seen.prompt, new RegExp(`${plain} is not a git checkout, so you have no worktree: write in place there\\. Nothing lands\\.\nTask: STUB_INSPECT$`));
			assert.equal(tool.details.merge, undefined);
			assert.doesNotMatch(tool.details.digest, /\[merge:/);
		});

		describe("with a registered workspace provider", () => {
			const registered = globalThis as { [WORKSPACE_PROVIDER]?: WorkspaceProvider };
			const made: string[] = [], removed: string[] = [];
			afterAll(() => delete registered[WORKSPACE_PROVIDER]);
			const claiming = (root: string, base: string): WorkspaceProvider => ({
				claims: async (dir) => dir === root,
				create: async (_dir, name) => (made.push(name), fs.mkdirSync(path.join(base, name), { recursive: true }), { path: path.join(base, name) }),
				remove: async (dir) => void removed.push(dir),
			});

			test("a writer in a claimed non-git root works in the provider's worktree, scoped to exactly it, and nothing lands", async () => {
				const root = fs.realpathSync(tempDir("pi-context-ws"));
				const out = fs.realpathSync(tempDir("pi-context-ws-out"));
				afterAll(() => [root, out].forEach((dir) => fs.rmSync(dir, { recursive: true })));
				fs.mkdirSync(path.join(root, "pkg", ".git"), { recursive: true });
				registered[WORKSPACE_PROVIDER] = claiming(root, out);
				const { tool } = await fork({ task: "STUB_INSPECT", role: "writer", name: "wsw", target: root }, repo);
				const seen = JSON.parse(tool.content[0].text.split("\n")[0]);
				assert.deepEqual(made, ["wsw"]);
				assert.equal(seen.cwd, path.join(out, "wsw"));
				assert.deepEqual([seen.handshake.worktree, seen.handshake.repo], [path.join(out, "wsw"), undefined]);
				assert.equal(tool.details.merge, undefined);
			});

			test("a failure before the child starts removes the provider's worktree", async () => {
				const root = fs.realpathSync(tempDir("pi-context-ws-fail"));
				afterAll(() => fs.rmSync(root, { recursive: true }));
				registered[WORKSPACE_PROVIDER] = claiming(root, root);
				removed.length = 0;
				const { tool } = await fork({ task: "hi", role: "writer", name: "wsearly", target: root }, repo, { activeTools: [], allTools: undefined as never });
				assert.match(tool.details.digest, /^\[fork wsearly failed\]/);
				assert.deepEqual(removed, [path.join(root, "wsearly")]);
			});

			test("a fork_resume that fails before its child starts keeps the worktree it did not create", async () => {
				const root = fs.realpathSync(tempDir("pi-context-ws"));
				const out = fs.realpathSync(tempDir("pi-context-ws-out"));
				afterAll(() => [root, out].forEach((dir) => fs.rmSync(dir, { recursive: true })));
				registered[WORKSPACE_PROVIDER] = claiming(root, out);
				const main = { activeTools: ["read", "codemode"], allTools: [{ name: "read" }, { name: "codemode" }] as never };
				const { tools, ctx } = await start({ task: "STUB_REPORT", role: "writer", name: "wskeep", target: root }, repo, main);
				const run = () => registryOf().all().find((candidate) => candidate.name === "wskeep")!;
				await eventually(() => !isLive(run()));
				removed.length = 0;
				main.allTools = undefined as never;
				await tools.fork_resume.execute("r", { name: "wskeep", task: "hi" }, undefined, undefined, ctx);
				await eventually(() => run().state === "failed");
				assert.deepEqual(removed, []);
			});

			test("fork_resume continues a writer in the provider worktree it started in", async () => {
				const root = fs.realpathSync(tempDir("pi-context-ws"));
				const out = fs.realpathSync(tempDir("pi-context-ws-out"));
				afterAll(() => [root, out].forEach((dir) => fs.rmSync(dir, { recursive: true })));
				registered[WORKSPACE_PROVIDER] = claiming(root, out);
				const { tools, appended, ctx } = await start({ task: "STUB_REPORT", role: "writer", name: "wsresume", target: root }, repo);
				const run = () => registryOf().all().find((candidate) => candidate.name === "wsresume")!;
				await eventually(() => !isLive(run()));
				await tools.fork_resume.execute("r", { name: "wsresume", task: "STUB_INSPECT" }, undefined, undefined, ctx);
				await eventually(() => appended.length > 1);
				const seen = JSON.parse((appended.at(-1)![1] as { text: string }).text.split("\n")[0].replace(/^echo: /, ""));
				assert.deepEqual([seen.cwd, seen.handshake.worktree], [path.join(out, "wsresume"), path.join(out, "wsresume")]);
				assert.equal(run().worktree, path.join(out, "wsresume"));
			});

			test("fork_resume with role writer gives a reader in a claimed non-git root a provider worktree", async () => {
				const root = fs.realpathSync(tempDir("pi-context-ws"));
				const out = fs.realpathSync(tempDir("pi-context-ws-out"));
				afterAll(() => [root, out].forEach((dir) => fs.rmSync(dir, { recursive: true })));
				registered[WORKSPACE_PROVIDER] = claiming(root, out);
				const { tools, appended, ctx } = await start({ task: "STUB_REPORT", name: "wsup", target: root }, repo);
				const run = () => registryOf().all().find((candidate) => candidate.name === "wsup")!;
				await eventually(() => !isLive(run()));
				await tools.fork_resume.execute("r", { name: "wsup", task: "STUB_INSPECT", role: "writer" }, undefined, undefined, ctx);
				await eventually(() => appended.length > 1);
				const seen = JSON.parse((appended.at(-1)![1] as { text: string }).text.split("\n")[0].replace(/^echo: /, ""));
				assert.deepEqual([seen.cwd, seen.handshake.worktree], [path.join(out, "wsup"), path.join(out, "wsup")]);
				assert.equal(run().worktree, path.join(out, "wsup"));
			});

			test("an unclaimed non-git directory still writes in place", async () => {
				const plain = fs.realpathSync(tempDir("pi-context-ws-plain"));
				afterAll(() => fs.rmSync(plain, { recursive: true }));
				registered[WORKSPACE_PROVIDER] = claiming("/nowhere", plain);
				const { tool } = await fork({ task: "STUB_INSPECT", role: "writer", name: "unclaimed", target: plain }, repo);
				assert.equal(JSON.parse(tool.content[0].text.split("\n")[0]).handshake.worktree, plain);
			});
		});

		test("a failure before the child starts removes the clean worktree and its branch", async () => {
			const failed = (await fork({ task: "hi", role: "writer", name: "early" }, repo, { activeTools: [], allTools: undefined as never })).tool;
			assert.match(failed.details.digest, /^\[fork early failed\][\s\S]*\[merge: worktree removed: clean\]/);
			assert.equal(execFileSync("git", ["-C", repo, "branch", "--list", "fork/early"], { encoding: "utf8" }), "");
		});
	});
});
