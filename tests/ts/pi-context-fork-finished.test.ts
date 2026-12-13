import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { after, before, beforeEach, describe, test } from "node:test";
import { tempDir } from "./helpers.ts";
import { git, newRepo } from "./merge-helpers.ts";
import { childGuard, COLD_CARD, ROLES } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/roles.ts";
import { isLive, registryOf } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/registry.ts";
import { STUB_LOCK } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/forks/cache/stub-lock.ts";
import { agentDir, limit, MAIN_TOOLS, eventually, start, fork, resetForks } from "./fork-harness.ts";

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

		test("fork_steer names the team of a live member it cannot reach", async () => {
			const { tools, ctx } = await fork({ task: "STUB_REPORT", name: "mem2" });
			const member = { ...registryOf().all().find((run) => run.name === "mem2")!, state: "running" as const };
			const teamFiles = tempDir("team-files");
			fs.writeFileSync(path.join(teamFiles, "members.json"), JSON.stringify([member]));
			registryOf().restore([{ ...member, id: "team2", name: "team-b", role: "team", files: teamFiles }]);
			await assert.rejects(tools.fork_steer.execute("s", { name: "mem2", message: "hi" }, undefined, undefined, ctx), /member of team team-b.*fork_steer team-b/);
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
			assert.deepEqual(runs.map((entry) => [entry.from, entry.cacheKey]), Array(3).fill([source.from, key]));
		});

		test("cold forks on one model and effort start from one stub, built once even when they start together", async () => {
			const { tools, ctx } = await start({ task: "STUB_REPORT", name: "warm" });
			const cold = (name: string, model: string) => tools.fork.execute("call-2", { task: "STUB_REPORT", name, model }, undefined, undefined, ctx);
			await Promise.all([cold("cs1", "prov/cheap:low"), cold("cs2", "prov/cheap:low"), cold("cs3", "prov/cheap:low"), cold("cs4", "prov/cheap:high")]);
			const runs = registryOf().all();
			const stubs = runs.filter((run) => run.name.startsWith("stub-")).sort((a, b) => a.model!.localeCompare(b.model!));
			assert.deepEqual(stubs.map((stub) => stub.model), ["prov/cheap:high", "prov/cheap:low"]);
			assert.deepEqual(["cs1", "cs2", "cs3", "cs4"].map((name) => runs.find((run) => run.name === name)?.from), [stubs[1].name, stubs[1].name, stubs[1].name, stubs[0].name]);
		});

		test("cold forks of two sessions that start together share one published stub", async () => {
			const sessions = await Promise.all(["s1", "s2"].map((name) => start({ task: "STUB_REPORT", name, model: "prov/cheap" })));
			await eventually(() => ["s1", "s2"].every((name) => registryOf().all().find((run) => run.name === name)?.state === "done"));
			const runs = registryOf().all();
			const stubs = runs.filter((run) => run.name.startsWith("stub-"));
			assert.equal(stubs.length, 1);
			assert.deepEqual(["s1", "s2"].map((name) => runs.find((run) => run.name === name)?.from), [stubs[0].name, stubs[0].name]);
			assert.deepEqual(fs.readdirSync(path.join(agentDir, "pi-context", "stubs")), [stubs[0].name.slice("stub-".length)]);
			assert.equal(sessions.length, 2);
		});

		test("a stale lock of a dead build is replaced, and an urgent fork starts without the stub while a live build holds the lock", async () => {
			const stubs = path.join(agentDir, "pi-context", "stubs");
			await fork({ task: "STUB_REPORT", name: "l1", model: "prov/cheap" });
			const [published] = fs.readdirSync(stubs);
			fs.rmSync(path.join(stubs, published), { recursive: true });
			const lock = path.join(stubs, `${published}.lock`);
			fs.writeFileSync(lock, "");
			fs.utimesSync(lock, new Date(0), new Date(0));
			await fork({ task: "STUB_REPORT", name: "l2", model: "prov/cheap" });
			assert.deepEqual(fs.readdirSync(stubs), [published]);
			assert.equal(registryOf().all().filter((run) => run.name.startsWith("stub-")).length, 2);
			fs.rmSync(path.join(stubs, published), { recursive: true });
			fs.writeFileSync(lock, "other");
			await fork({ task: "STUB_REPORT", name: "l3", model: "prov/cheap", priority: "urgent" }).finally(() => fs.rmSync(lock));
			assert.equal(registryOf().all().find((run) => run.name === "l3")?.state, "done");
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

		test("a cold worker that waits on a stub build when the session reloads starts again in the next session", async () => {
			limit(1);
			const gate = path.join(agentDir, "gate-stub-reload");
			const { sent, ctx, background, handlers, begin, launch } = await start({ task: `STUB_GATE:${gate}`, name: "holder" });
			await launch({ task: "STUB_REPORT", name: "waiter", model: "prov/cheap" });
			background.shutdown();
			await handlers.session_shutdown({ reason: "reload" });
			await new Promise((resolve) => setTimeout(resolve, 300));
			await begin({ reason: "reload" }, ctx);
			fs.writeFileSync(gate, "");
			await eventually(() => registryOf().all().find((run) => run.name === "waiter")?.state === "done");
			assert.equal(registryOf().all().find((run) => run.name === "waiter")?.state, "done");
			assert.ok(sent.some(([message]) => /resumed forks: waiter/.test(message.content)));
			assert.ok(!sent.some(([message]) => /waiter failed|was not published/.test(message.content)));
		});

		test("a stub build neither refreshes nor removes a lock that another build took over", async () => {
			limit(1);
			const staleMs = STUB_LOCK.staleMs;
			STUB_LOCK.staleMs = 300;
			const stubs = path.join(agentDir, "pi-context", "stubs");
			let lock = "";
			try {
				const gate = path.join(agentDir, "gate-stub-takeover");
				const { launch } = await start({ task: `STUB_GATE:${gate}`, name: "holder2" });
				await launch({ task: "STUB_REPORT", name: "taken", model: "prov/cheap" });
				lock = path.join(stubs, fs.readdirSync(stubs).find((entry) => entry.endsWith(".lock"))!);
				fs.writeFileSync(lock, "other");
				const old = new Date(Date.now() - 60_000);
				fs.utimesSync(lock, old, old);
				await new Promise((resolve) => setTimeout(resolve, STUB_LOCK.staleMs));
				assert.equal(fs.statSync(lock).mtimeMs, old.getTime());
				fs.writeFileSync(gate, "");
				const stubDone = () => registryOf().all().some((run) => run.name.startsWith("stub-") && run.state === "done");
				await eventually(stubDone);
				assert.ok(stubDone());
				assert.equal(fs.readFileSync(lock, "utf8"), "other");
			} finally {
				STUB_LOCK.staleMs = staleMs;
				if (lock) fs.rmSync(lock, { force: true });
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

		test("a stub build whose end event was missed is still published and unlocked", async () => {
			const beatMs = STUB_LOCK.beatMs;
			STUB_LOCK.beatMs = 20;
			const registry = registryOf();
			const onChange = registry.onChange;
			const unsubscribes: (() => void)[] = [];
			registry.onChange = (listener) => {
				const unsubscribe = onChange.call(registry, listener);
				unsubscribes.push(unsubscribe);
				return unsubscribe;
			};
			try {
				await start({ task: "STUB_REPORT", name: "missed", model: "prov/cheap" });
				registry.onChange = onChange;
				unsubscribes.at(-1)!();
				const done = () => registry.all().find((run) => run.name === "missed")?.state === "done";
				await eventually(done, 30_000);
				assert.deepEqual(fs.readdirSync(path.join(agentDir, "pi-context", "stubs")).filter((entry) => entry.endsWith(".lock")), []);
			} finally {
				registry.onChange = onChange;
				STUB_LOCK.beatMs = beatMs;
			}
		});

		test("a changed rules file, ancestor AGENTS.md or SYSTEM.md builds a new stub", async () => {
			const root = fs.realpathSync(tempDir("pi-context-prompt"));
			after(() => fs.rmSync(root, { recursive: true }));
			const cwd = path.join(root, "a", "b");
			fs.mkdirSync(path.join(cwd, ".pi"), { recursive: true });
			const rules = path.join(agentDir, "AGENTS.delegate.md");
			fs.writeFileSync(path.join(agentDir, "AGENTS.md"), "main rules");
			after(() => [rules, path.join(agentDir, "AGENTS.md")].forEach((file) => fs.rmSync(file)));
			const from = (name: string) => registryOf().all().find((run) => run.name === name)?.from;
			const changes = [() => undefined, () => fs.writeFileSync(rules, "a new rule"), () => fs.writeFileSync(path.join(root, "AGENTS.md"), "ancestor rule"), () => fs.writeFileSync(path.join(cwd, ".pi", "SYSTEM.md"), "system prompt")];
			for (const [at, change] of changes.entries()) {
				change();
				await fork({ task: "STUB_REPORT", name: `p${at}`, model: "prov/cheap" }, cwd);
			}
			assert.equal(new Set(changes.map((_, at) => from(`p${at}`))).size, changes.length);
		});

		test("a changed skill description of the role builds a new stub", async () => {
			const role = ROLES.reader;
			const skills = role.skills;
			role.skills = ["demo"];
			const skill = path.join(agentDir, "skills", "demo");
			fs.mkdirSync(skill, { recursive: true });
			after(() => fs.rmSync(skill, { recursive: true }));
			try {
				for (const description of ["first", "second"]) {
					fs.writeFileSync(path.join(skill, "SKILL.md"), `---\nname: demo\ndescription: ${description}\n---\nBody`);
					await fork({ task: "STUB_REPORT", name: `k-${description}`, model: "prov/cheap" });
				}
			} finally {
				role.skills = skills;
			}
			const from = (name: string) => registryOf().all().find((run) => run.name === name)?.from;
			assert.notEqual(from("k-first"), from("k-second"));
		});

		test("a stub published while a build waits for the lock is used, not built again", async () => {
			const stubs = path.join(agentDir, "pi-context", "stubs");
			await fork({ task: "STUB_REPORT", name: "w1", model: "prov/cheap" });
			const [published] = fs.readdirSync(stubs);
			const aside = path.join(agentDir, "stub-aside");
			fs.renameSync(path.join(stubs, published), aside);
			const open = fs.openSync;
			fs.openSync = ((file: fs.PathLike, flags: fs.OpenMode, mode?: fs.Mode) => {
				if (String(file).endsWith(".lock")) {
					fs.openSync = open;
					fs.renameSync(aside, path.join(stubs, published));
				}
				return open(file, flags, mode);
			}) as typeof fs.openSync;
			try {
				await fork({ task: "STUB_REPORT", name: "w2", model: "prov/cheap" });
			} finally {
				fs.openSync = open;
			}
			assert.equal(registryOf().all().filter((run) => run.name.startsWith("stub-")).length, 1);
			assert.equal(fs.existsSync(path.join(stubs, `${published}.lock`)), false);
			assert.equal(registryOf().all().find((run) => run.name === "w2")?.state, "done");
		});

		test("a stub that is still building cannot be steered, cancelled, resumed or forked from by name", async () => {
			process.env.STUB_LOG = path.join(agentDir, "building.log");
			try {
				const { tools, ctx } = await start({ task: "STUB_REPORT", name: "q1", model: "prov/cheap" });
				const stub = registryOf().all().find((run) => run.name.startsWith("stub-"))!;
				assert.equal(isLive(stub), true);
				const calls = [
					() => tools.fork_steer.execute("s", { name: stub.name, message: "x" }, undefined, undefined, ctx),
					() => tools.fork_cancel.execute("c", { name: stub.name }, undefined, undefined, ctx),
					() => tools.fork_resume.execute("r", { name: stub.name }, undefined, undefined, ctx),
					() => tools.fork_resume.execute("r", { name: stub.name, task: "x" }, undefined, undefined, ctx),
					() => tools.fork.execute("f", { task: "x", from: stub.name }, undefined, undefined, ctx),
				];
				for (const call of calls) await assert.rejects(call(), /no (live background|lost|finished) fork/);
				assert.equal(registryOf().get(stub.id)!.next, undefined);
				assert.equal(isLive(registryOf().get(stub.id)!), true);
				await eventually(() => registryOf().all().find((run) => run.name === "q1")?.state === "done");
			} finally {
				delete process.env.STUB_LOG;
			}
		});

		test("the stub is private and immutable: no from or resume reaches it, and children copy it", async () => {
			const { tools, ctx } = await fork({ task: "STUB_REPORT", name: "h1", model: "prov/cheap" });
			const stub = registryOf().all().find((run) => run.name.startsWith("stub-"))!;
			const published = path.join(agentDir, "pi-context", "stubs", stub.name.slice("stub-".length), "session", "session.jsonl");
			const before = fs.readFileSync(published, "utf8");
			assert.equal(stub.stub, "reader");
			await assert.rejects(tools.fork.execute("call-2", { task: "x", from: stub.name }, undefined, undefined, ctx), /no finished fork/);
			await assert.rejects(tools.fork_resume.execute("r", { name: stub.name, task: "x" }, undefined, undefined, ctx));
			await tools.fork.execute("call-3", { task: "STUB_REPORT", name: "h2", model: "prov/cheap" }, undefined, undefined, ctx);
			assert.equal(fs.readFileSync(published, "utf8"), before);
			assert.notEqual(registryOf().all().find((run) => run.name === "h2")?.files, stub.files);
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

		describe("in another role", () => {
			const direct = (name: string) => ({ name, description: name, parameters: {}, exposure: "direct" });
			const main = { activeTools: ["read", "codemode"], allTools: [...MAIN_TOOLS, direct("edit"), direct("write"), { name: "mcp__memory__create_entities", description: "c", parameters: {}, exposure: "codemode" }] };
			const writerRules = path.join(agentDir, "AGENTS.writer.md");
			before(() => fs.writeFileSync(writerRules, "WRITER ONLY RULES"));
			after(() => fs.rmSync(writerRules));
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

			test("a cold writer's first message holds its role and the writer rules, a cold reader's neither, and both share one stub", async () => {
				const target = scratch();
				const writer = inspect((await fork({ task: "STUB_INSPECT", role: "writer", name: "cw1", model: "prov/cheap", target }, process.cwd(), main)).tool);
				const reader = inspect((await fork({ task: "STUB_INSPECT", name: "cr1", model: "prov/cheap", target }, process.cwd(), main)).tool);
				assert.ok(writer.prompt.startsWith(`${ROLES.writer.duty}\n\nYou work in your worktree ${writer.handshake.worktree}, not in the directory your system prompt names.\n\nWRITER ONLY RULES\n\n`), writer.prompt);
				assert.doesNotMatch(reader.prompt, /not in the directory your system prompt names/);
				assert.doesNotMatch(`${writer.prompt}${reader.prompt}`, /Your role is now/);
				assert.ok(reader.prompt.startsWith(`${ROLES.reader.duty}\n\n`), reader.prompt);
				assert.doesNotMatch(reader.prompt, /WRITER ONLY RULES|Commit your work there/);
				const runs = registryOf().all();
				assert.deepEqual(runs.filter((run) => run.name.startsWith("stub-")).map((run) => run.role), ["reader"]);
				assert.equal(runs.find((run) => run.name === "cw1")!.from, runs.find((run) => run.name === "cr1")!.from);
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
