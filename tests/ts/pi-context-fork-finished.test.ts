import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, test } from "vitest";
import { tempDir } from "./helpers.ts";
import { git, newRepo } from "./merge-helpers.ts";
import { childGuard, COLD_CARD, ROLES } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/roles.ts";
import { registryOf } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/registry.ts";
import { STUB_LOCK } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/forks/cache/stub-lock.ts";
import { agentDir, limit, MAIN_TOOLS, eventually, start, fork, resetForks, settle } from "./fork-harness.ts";

describe("fork tool", () => {
	beforeEach(resetForks);

	describe("from a finished fork", () => {
		const inspect = (tool: any) => JSON.parse(tool.content[0].text.split("\n")[0].replace(/^echo: /, ""));

		test("a warm source's seed is copied into a new child on the source's model, which keeps the source's inherited", async () => {
			const { tool: source, tools, ctx } = await fork({ task: "STUB_INSPECT", name: "src" });
			const sourceSeed = inspect(source).seed;
			const child = inspect(await tools.fork.execute("call-2", { task: "STUB_INSPECT", name: "kid", from: "src" }, undefined, undefined, { ...ctx, model: { provider: "other", id: "x" } }));
			assert.deepEqual(child.args.slice(4, 8), ["--model", "prov/mod", "--thinking", "high"]);
			assert.notEqual(child.seed[0].id, sourceSeed[0].id);
			assert.deepEqual(child.seed[0].piContextFork, { parentSessionId: sourceSeed[0].id, inherited: "r1" });
			assert.deepEqual(child.seed.slice(1), sourceSeed.slice(1));
			assert.equal(child.handshake.inherited, "r1");
			assert.equal(child.prompt, "Task: STUB_INSPECT");
			assert.equal(child.env.mode, "from");
			const [src, kid] = ["src", "kid"].map((name) => registryOf().all().find((run) => run.name === name)!);
			assert.notEqual(kid.files, src.files);
		});

		test("a child of a warm source bills none of the source's turns", async () => {
			const { tools, ctx } = await fork({ task: "STUB_REPORT STUB_TURN", name: "wsrc" });
			await tools.fork.execute("call-2", { task: "STUB_REPORT", name: "w1", from: "wsrc" }, undefined, undefined, ctx);
			const billed = (name: string) => {
				const run = registryOf().all().find((candidate) => candidate.name === name)!;
				return fs.readFileSync(path.join(agentDir, "sessions", "pi-context", `${name}-${run.id}.jsonl`), "utf8").trim().split("\n").slice(1).map((line) => JSON.parse(line).id);
			};
			assert.deepEqual([billed("wsrc"), billed("w1")], [[`a-${registryOf().all().find((candidate) => candidate.name === "wsrc")!.id}`], []]);
		});

		test("fork_resume and from reach a finished member of a team by name", async () => {
			const { tools, ctx } = await fork({ task: "STUB_REPORT", name: "mem1" });
			const member = registryOf().all().find((run) => run.name === "mem1")!;
			const teamFiles = tempDir("team-files");
			fs.writeFileSync(path.join(teamFiles, "members.json"), JSON.stringify([member]));
			registryOf().restore([{ ...member, id: "team1", name: "team-a", role: "team", files: teamFiles }]);
			assert.match(String((await tools.fork_resume.execute("r", { name: "mem1", task: "STUB_REPORT" }, undefined, undefined, ctx)).content[0].text), /continued fork mem1/);
			assert.doesNotMatch(String((await tools.fork.execute("c", { task: "STUB_REPORT", name: "kid", from: "mem1" }, undefined, undefined, ctx)).content?.[0]?.text ?? ""), /no finished fork/);
		});

		test("fork_steer reaches a live member through its team", async () => {
			const { tools, ctx } = await fork({ task: "STUB_REPORT", name: "mem2" });
			const member = { ...registryOf().all().find((run) => run.name === "mem2")!, state: "running" as const };
			const teamFiles = tempDir("team-files");
			fs.writeFileSync(path.join(teamFiles, "members.json"), JSON.stringify([member]));
			registryOf().restore([{ ...member, id: "team2", name: "team-b", role: "team", files: teamFiles }]);
			await assert.rejects(tools.fork_steer.execute("s", { name: "mem2", message: "hi" }, undefined, undefined, ctx), /no live background fork team-b/);
		});

		test("from fails with a model, and with a name that has no finished fork", async () => {
			await fork({ task: "STUB_REPORT", name: "done1" });
			assert.match(String((await fork({ task: "x", from: "done1", model: "prov/cheap" })).tool), /from runs at the source's model and effort: drop model/);
			assert.match(String((await fork({ task: "x", from: "nope" })).tool), /no finished fork nope\. Finished: done1/);
		});

		test("a fork that failed before it started tells fork_resume with a task and from to call fork again", async () => {
			const repo = newRepo();
			const { tools, ctx } = await fork({ task: "STUB_REPORT", role: "writer", name: "unstarted", branch: "main", base: "main", mode: "cold" }, repo);
			await eventually(() => registryOf().all().find((run) => run.name === "unstarted")?.state === "failed");
			for (const call of [() => tools.fork_resume.execute("r", { name: "unstarted", task: "x" }, undefined, undefined, ctx), () => tools.fork.execute("f", { task: "x", from: "unstarted" }, undefined, undefined, ctx)]) await assert.rejects(call(), /fork unstarted failed before it started, so it has no session to continue: call fork again with its task, or fork_resume unstarted with no task to retry it as the same fork call/);
		});

		test("an empty or blank branch is treated as omitted, not passed to git", async () => {
			const repo = newRepo();
			for (const [name, branch] of [["nobranch1", ""], ["nobranch2", "  "]]) {
				const { tool } = await fork({ task: "STUB_REPORT", role: "writer", name, branch }, repo);
				assert.doesNotMatch(String(tool), /not a valid branch name/);
				assert.equal(registryOf().all().some((run) => run.name === name), true);
			}
		});

		test("fork_resume without a task retries a fork that failed before it started as the same fork call", async () => {
			const repo = newRepo();
			fs.mkdirSync(path.join(agentDir, "pi-context", "worktrees"), { recursive: true });
			const held = path.join(path.dirname(repo), `${path.basename(repo)}-held`);
			git(repo, "worktree", "add", "-b", "topic", held);
			const { tool, tools, ctx } = await fork({ task: "STUB_REPORT", role: "writer", name: "retry1", branch: "topic", base: "main" }, repo);
			assert.match(String(tool), /the local branch topic is checked out in .*call fork_resume retry1 with no task to retry it as the same fork call/);
			assert.equal(registryOf().all().some((run) => run.name === "retry1"), false);
			await assert.rejects(tools.fork_resume.execute("r0", { name: "retry1", task: "x" }, undefined, undefined, ctx), /fork retry1 failed before it started.*fork_resume retry1 with no task to retry it as the same fork call/);
			git(repo, "worktree", "remove", held);
			assert.match(String((await tools.fork_resume.execute("r1", { name: "retry1" }, undefined, undefined, ctx)).content[0].text), /fork retry1/);
			const run = registryOf().all().find((candidate) => candidate.name === "retry1")!;
			assert.equal(run.role, "writer");
			assert.equal(run.branch, "topic");
			assert.equal(run.task, "STUB_REPORT");
			await assert.rejects(tools.fork_resume.execute("r2", { name: "retry1" }, undefined, undefined, ctx), /no lost fork retry1 to resume/);
		});

		test("a cold source's session is copied into each child's own files, which continue it on the source's model and effort", async () => {
			const { tools, ctx } = await fork({ task: "STUB_REPORT", name: "csrc", model: "prov/cheap:low" });
			const source = registryOf().all().find((run) => run.name === "csrc")!;
			const children = await Promise.all(["c1", "c2"].map(async (name) => inspect(await tools.fork.execute("call-2", { task: "STUB_INSPECT", name, from: "csrc" }, undefined, undefined, ctx))));
			const files = ["c1", "c2"].map((name) => registryOf().all().find((run) => run.name === name)!.files!);
			assert.deepEqual(children.map((child) => child.args.slice(0, 6)), files.map((dir) => ["--mode", "rpc", "--session", path.join(dir, "session", "session.jsonl"), "--model", "prov/cheap:low"]));
			assert.equal(children[0].prompt, "Task: STUB_INSPECT");
			const lines = (dir: string) => fs.readFileSync(path.join(dir, "session", "session.jsonl"), "utf8").trim().split("\n").map((line) => JSON.parse(line));
			const [header, ...rest] = lines(source.files!);
			for (const dir of files) {
				const [copied] = lines(dir);
				assert.notEqual(copied.id, header.id);
				assert.equal(copied.piContextFork.parentSessionId, header.id);
				assert.deepEqual(lines(dir).slice(1, rest.length + 1), rest);
			}
			const key = source.cacheKey ?? header.id;
			assert.deepEqual(children.map(({ handshake }) => [handshake.inherited, handshake.cacheKey]), [[undefined, key], [undefined, key]]);
			const grandchild = inspect(await tools.fork.execute("call-3", { task: "STUB_INSPECT", name: "c3", from: "c1" }, undefined, undefined, ctx));
			assert.equal(grandchild.handshake.cacheKey, key);
			const runs = ["c1", "c2", "c3"].map((name) => registryOf().all().find((run) => run.name === name)!);
			assert.deepEqual(runs.map((entry) => [entry.from, entry.cacheKey]), Array(3).fill(["csrc", key]));
		});

		test("a cold worker whose stub build waits for a slot past the lock's stale time starts once a slot frees", async () => {
			limit(1);
			const staleMs = STUB_LOCK.staleMs;
			try {
				const gate = path.join(agentDir, "gate-stub-queue");
				const { sent, launch } = await start({ task: `STUB_GATE:${gate}`, name: "holder" });
				await launch({ task: "STUB_REPORT", name: "waiter", model: "prov/cheap" });
				STUB_LOCK.staleMs = 300;
				const stubs = path.join(agentDir, "pi-context", "stubs");
				const lock = path.join(stubs, fs.readdirSync(stubs).find((entry) => entry.endsWith(".lock"))!);
				const stale = new Date(Date.now() - 3 * STUB_LOCK.staleMs);
				fs.utimesSync(lock, stale, stale);
				await new Promise((resolve) => setTimeout(resolve, STUB_LOCK.staleMs));
				fs.writeFileSync(gate, "");
				await eventually(() => registryOf().all().find((run) => run.name === "waiter")?.state === "done");
				assert.equal(registryOf().all().find((run) => run.name === "waiter")?.state, "done");
				assert.ok(!sent.some(([message]) => /waiter failed/.test(message.content)));
			} finally {
				STUB_LOCK.staleMs = staleMs;
			}
		});

		test("a stub published between the waiter's checks is used, not reported as unpublished", async () => {
			const stubs = path.join(agentDir, "pi-context", "stubs");
			await fork({ task: "STUB_REPORT", name: "r1", model: "prov/cheap" });
			const [published] = fs.readdirSync(stubs);
			const aside = path.join(agentDir, "stub-race-aside");
			fs.renameSync(path.join(stubs, published), aside);
			const lock = path.join(stubs, `${published}.lock`);
			fs.writeFileSync(lock, "other");
			const stat = fs.statSync;
			fs.statSync = ((file: fs.PathLike, options?: fs.StatSyncOptions) => {
				if (String(file) !== lock || !new Error().stack?.includes("awaitStub")) return stat(file, options);
				fs.statSync = stat;
				fs.renameSync(aside, path.join(stubs, published));
				fs.rmSync(lock);
				return undefined;
			}) as typeof fs.statSync;
			await fork({ task: "STUB_REPORT", name: "r2", model: "prov/cheap" }).finally(() => (fs.statSync = stat));
			assert.equal(registryOf().all().find((run) => run.name === "r2")?.state, "done");
		});

		test("a changed rules file, ancestor AGENTS.md or SYSTEM.md makes the next first cold worker publish a new stub", async () => {
			const root = fs.realpathSync(tempDir("pi-context-prompt"));
			afterAll(() => fs.rmSync(root, { recursive: true }));
			const cwd = path.join(root, "a", "b");
			fs.mkdirSync(path.join(cwd, ".pi"), { recursive: true });
			const rules = path.join(agentDir, "AGENTS.delegate.md");
			fs.writeFileSync(path.join(agentDir, "AGENTS.md"), "main rules");
			afterAll(() => [rules, path.join(agentDir, "AGENTS.md")].forEach((file) => fs.rmSync(file)));
			const stubs = () => fs.existsSync(path.join(agentDir, "pi-context", "stubs")) ? fs.readdirSync(path.join(agentDir, "pi-context", "stubs")).filter((entry) => !entry.endsWith(".lock")).length : 0;
			const changes = [() => undefined, () => fs.writeFileSync(rules, "a new rule"), () => fs.writeFileSync(path.join(root, "AGENTS.md"), "ancestor rule"), () => fs.writeFileSync(path.join(cwd, ".pi", "SYSTEM.md"), "system prompt")];
			for (const [at, change] of changes.entries()) {
				change();
				const before = stubs();
				await fork({ task: "STUB_REPORT", name: `p${at}`, model: "prov/cheap" }, cwd);
				await eventually(() => stubs() === before + 1);
			}
		});

		test("a changed skill description of the role makes the next first cold worker publish a new stub", async () => {
			const stubs = () => fs.existsSync(path.join(agentDir, "pi-context", "stubs")) ? fs.readdirSync(path.join(agentDir, "pi-context", "stubs")).filter((entry) => !entry.endsWith(".lock")).length : 0;
			const role = ROLES.reader;
			const skills = role.skills;
			role.skills = ["demo"];
			const skill = path.join(agentDir, "skills", "demo");
			fs.mkdirSync(skill, { recursive: true });
			afterAll(() => fs.rmSync(skill, { recursive: true }));
			try {
				for (const description of ["first", "second"]) {
					fs.writeFileSync(path.join(skill, "SKILL.md"), `---\nname: demo\ndescription: ${description}\n---\nBody`);
					const before = stubs();
					await fork({ task: "STUB_REPORT", name: `k-${description}`, model: "prov/cheap" });
					await eventually(() => stubs() === before + 1);
				}
			} finally {
				role.skills = skills;
			}
		});

		test("the published stub is private and immutable: no from or resume reaches it, and children copy it", async () => {
			const { tools, ctx } = await fork({ task: "STUB_REPORT", name: "h1", model: "prov/cheap" });
			const stubs = path.join(agentDir, "pi-context", "stubs");
			await eventually(() => fs.readdirSync(stubs).some((entry) => !entry.endsWith(".lock")));
			const hash = fs.readdirSync(stubs).find((entry) => !entry.endsWith(".lock"))!;
			const published = path.join(stubs, hash, "session", "session.jsonl");
			const before = fs.readFileSync(published, "utf8");
			await assert.rejects(tools.fork.execute("call-2", { task: "x", from: `stub-${hash}` }, undefined, undefined, ctx), /no finished fork/);
			await assert.rejects(tools.fork_resume.execute("r", { name: `stub-${hash}`, task: "x" }, undefined, undefined, ctx));
			await tools.fork.execute("call-3", { task: "STUB_REPORT", name: "h2", model: "prov/cheap" }, undefined, undefined, ctx);
			assert.equal(fs.readFileSync(published, "utf8"), before);
			assert.ok(!registryOf().all().find((run) => run.name === "h2")!.files!.startsWith(path.join(stubs, hash)));
		});

		test("a follow-up from a writer defaults to the source's target", async () => {
			const other = fs.realpathSync(tempDir("pi-context-from-target"));
			const { tools, ctx } = await fork({ task: "STUB_REPORT", role: "writer", name: "wtsrc", target: other });
			await tools.fork.execute("call-2", { task: "STUB_REPORT", name: "wtkid", from: "wtsrc" }, undefined, undefined, ctx);
			assert.equal(registryOf().all().find((run) => run.name === "wtkid")!.target, other);
		});

		test("a follow-up falls back to the source's directory when the source's target was removed, but not for a target it is given", async () => {
			const gone = fs.realpathSync(tempDir("pi-context-from-gone"));
			const { tools, ctx } = await fork({ task: "STUB_REPORT", role: "writer", name: "gonesrc", target: gone }, newRepo());
			fs.rmSync(gone, { recursive: true });
			await tools.fork.execute("call-2", { task: "STUB_REPORT", name: "gonekid", from: "gonesrc" }, undefined, undefined, ctx);
			assert.equal(registryOf().all().find((run) => run.name === "gonekid")!.target, undefined);
			await assert.rejects(tools.fork.execute("call-3", { task: "STUB_REPORT", name: "gonekid2", from: "gonesrc", target: gone }, undefined, undefined, ctx), /does not exist/);
		});

		test("resuming a finished reader whose target was removed says so instead of failing to spawn", async () => {
			const gone = fs.realpathSync(tempDir("pi-context-resume-gone"));
			const { tools, ctx } = await fork({ task: "STUB_REPORT", name: "gonereader", target: gone });
			fs.rmSync(gone, { recursive: true });
			await assert.rejects(tools.fork_resume.execute("r", { name: "gonereader", task: "again" }, undefined, undefined, ctx), new RegExp(`target ${gone} does not exist`));
		});

		test("resuming a reader whose target was a landed writer's removed worktree runs in the writer's source checkout", async () => {
			const repo = newRepo();
			const { tools, ctx, appended, sent } = await fork({ task: "STUB_REPORT", role: "writer", name: "landedw", branch: "topicw", base: "main" }, repo);
			const tree = registryOf().all().find((run) => run.name === "landedw")!.tree!;
			fs.mkdirSync(tree.path, { recursive: true });
			await tools.fork.execute("call-2", { task: "STUB_REPORT", name: "treereader", target: tree.path }, undefined, undefined, ctx);
			fs.rmSync(tree.path, { recursive: true, force: true });
			const resumed = inspect(await settle(await tools.fork_resume.execute("r", { name: "treereader", task: "STUB_INSPECT" }, undefined, undefined, ctx), appended, sent));
			assert.ok(resumed.prompt.includes(`You run in its source checkout ${tree.repo}.`), resumed.prompt);
		});

		const removedReader = async (name: string, extra: Record<string, unknown> = {}) => {
			const repo = newRepo();
			const started = await fork({ task: "STUB_REPORT", role: "writer", name: `${name}w`, branch: `t${name}`, base: "main" }, repo);
			const tree = registryOf().all().find((run) => run.name === `${name}w`)!.tree!;
			fs.mkdirSync(tree.path, { recursive: true });
			await started.tools.fork.execute("call-2", { task: "STUB_REPORT", name, target: tree.path }, undefined, undefined, started.ctx);
			fs.rmSync(tree.path, { recursive: true, force: true });
			registryOf().update(registryOf().all().find((run) => run.name === name)!.id, extra);
			return { ...started, id: registryOf().all().find((run) => run.name === name)!.id };
		};

		test("a cold resume whose directory was removed puts the summary after the note", async () => {
			const { tools, ctx, appended, sent } = await removedReader("coldr", { context: 160_000 });
			const resumed = inspect(await settle(await tools.fork_resume.execute("r", { name: "coldr", task: "STUB_INSPECT" }, undefined, undefined, ctx), appended, sent));
			assert.match(resumed.prompt, /Your working directory [^\n]* was removed\. You run in its source checkout [^\n]*\.\n[\s\S]*Summary of your earlier tasks[\s\S]*SUMMARY OF MAIN/, resumed.prompt);
			assert.equal(resumed.prompt.match(/was removed/g).length, 1);
		});

		test("a resumed queued run keeps its saved message free of the removed-directory note", async () => {
			const { tools, ctx, id } = await removedReader("queuedr", { state: "lost", queued: { message: "Task: STUB_INSPECT", resume: false, mode: "warm" } });
			fs.mkdirSync(registryOf().get(id)!.files!, { recursive: true });
			fs.writeFileSync(path.join(registryOf().get(id)!.files!, "queued-entries.json"), "[]");
			limit(1);
			const holder = await start({ task: "STUB_HANG", name: "queueholder" });
			await tools.fork_resume.execute("r", { name: "queuedr" }, undefined, undefined, ctx);
			assert.equal(registryOf().get(id)?.queued?.message, "Task: STUB_INSPECT");
			holder.background.shutdown();
		});

		describe("in another role", () => {
			const direct = (name: string) => ({ name, description: name, parameters: {}, exposure: "direct" });
			const main = { activeTools: ["read", "codemode"], allTools: [...MAIN_TOOLS, direct("edit"), direct("write"), { name: "mcp__memory__create_entities", description: "c", parameters: {}, exposure: "codemode" }] };
			const writerRules = path.join(agentDir, "AGENTS.writer.md");
			beforeAll(() => fs.writeFileSync(writerRules, "WRITER ONLY RULES"));
			afterAll(() => fs.rmSync(writerRules));
			const scratch = () => fs.realpathSync(tempDir("pi-context-roles"));
			const declared = ({ bridge }: any) => [bridge.activeTools, bridge.tools.map(({ name }: any) => name)];

			test("a reader from a cold writer is told it is a reader and declares the writer's tools, which its role blocks", async () => {
				const { tool: source, tools, ctx } = await fork({ task: "STUB_INSPECT", role: "writer", name: "cwsrc", model: "prov/cheap", target: scratch() }, process.cwd(), main);
				const kid = inspect(await tools.fork.execute("call-2", { task: "STUB_INSPECT", name: "crkid", from: "cwsrc", role: "reader" }, undefined, undefined, ctx));
				assert.equal(kid.handshake.role, "reader");
				assert.equal(kid.card, COLD_CARD);
				assert.doesNotMatch(kid.card, /Commit your work there/);
				assert.ok(kid.prompt.startsWith(`Your role is now reader. Earlier role instructions no longer apply.\n\n${ROLES.reader.duty}\n\n`), kid.prompt);
				assert.doesNotMatch(kid.prompt, /WRITER ONLY RULES/);
				assert.deepEqual(declared(kid.handshake), declared(inspect(source).handshake));
				const guard = childGuard(path.join(registryOf().all().find((run) => run.name === "crkid")!.files!, "handshake.json"));
				for (const name of ["edit", "write"]) assert.match(String((guard({ toolName: name, input: { path: "x" } } as any, { cwd: process.cwd() } as any) as any)?.reason), /role reader may not use/);
			});

			test("a cold writer's first message holds its role and the writer rules, a cold reader's neither", async () => {
				const target = scratch();
				const writer = inspect((await fork({ task: "STUB_INSPECT", role: "writer", name: "cw1", model: "prov/cheap", target }, process.cwd(), main)).tool);
				const reader = inspect((await fork({ task: "STUB_INSPECT", name: "cr1", model: "prov/cheap", target }, process.cwd(), main)).tool);
				assert.ok(writer.prompt.startsWith(`${ROLES.writer.duty}\n\nYou work in your worktree ${writer.handshake.worktree}, not in the directory your system prompt names.\n\nWRITER ONLY RULES\n\n`), writer.prompt);
				assert.doesNotMatch(reader.prompt, /not in the directory your system prompt names/);
				assert.doesNotMatch(writer.prompt, /Your role is now/);
				assert.ok(reader.prompt.includes(ROLES.reader.duty), reader.prompt);
				assert.doesNotMatch(reader.prompt, /WRITER ONLY RULES|Commit your work there/);
				assert.deepEqual(declared(writer.handshake), declared(reader.handshake));
			});

			test("a warm fork from a reader as a writer is told its new role", async () => {
				const { tools, ctx } = await fork({ task: "STUB_REPORT", name: "wrsrc" });
				const kid = inspect(await tools.fork.execute("call-2", { task: "STUB_INSPECT", name: "wwkid", from: "wrsrc", role: "writer", target: scratch() }, undefined, undefined, ctx));
				assert.ok(kid.prompt.startsWith(`Your role is now writer. Earlier role instructions no longer apply.\n\n${ROLES.writer.duty}\n\n`), kid.prompt);
				assert.doesNotMatch(kid.prompt, /WRITER ONLY RULES/);
			});
		});
	});

});
