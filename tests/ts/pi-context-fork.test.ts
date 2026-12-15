import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { beforeEach, describe, test, vi } from "vitest";
import { getCurrentTools } from "@earendil-works/pi-ai";
import { tempDir, useEnv, spyFor } from "./helpers.ts";
import { ROLES } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/roles.ts";
import { registryOf } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/registry.ts";
import { coldArgs } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/forks/cold/skills.ts";
import { briefReason, coldLabel, KEEP_FINISHED_MS, maxWork, startCosts, resolveModel, seedEntries, summarizeSession, sweepFinished, NAMED_REF_MAX_CHARS, withNamedRefs, type Summarize } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/fork.ts";
import { WARM_FORK_MAX_TOKENS } from "./pi-context/config/settings-defaults.ts";
import { freshStartCost } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/forks/price.ts";
import { LONG_CACHE_MS } from "../../src/llm_prompts/prompts/pi/extensions/context-fold.ts";
import { user, assistantCalling, result, agentDir, state, MODEL_COSTS, limit, forkDirs, eventually, settle, start, fork, resetForks } from "./fork-harness.ts";


describe("maxWork", () => {
	test("reads maxWork of the installed forks.json, else defaults to 3", () => {
		const dir = tempDir("max-work");
		assert.equal(maxWork(dir), 3);
		fs.mkdirSync(path.join(dir, "pi-context"));
		fs.writeFileSync(path.join(dir, "pi-context", "forks.json"), JSON.stringify({ maxWork: 5 }));
		assert.equal(maxWork(dir), 5);
		fs.rmSync(dir, { recursive: true });
	});
});

describe("seedEntries", () => {
	test("a call nested in another, like one from codemode, cuts before its parent's message", () => {
		const branch = [user("u1"), assistantCalling("a1", "c1"), result("r1", "c1"), assistantCalling("a2", "c2"), result("r2", "c2")];
		assert.deepEqual(seedEntries(branch as any, "c2/1").map((entry) => entry.id), ["u1", "a1", "r1"]);
	});
});

describe("withNamedRefs", () => {
	const capped = (ref: string, text: string) => ({ type: "custom", id: ref, customType: "result-cap", data: { ref, text } });
	const branch = [capped("rc-fork-rv-1-toolu_a", "review findings"), capped("rc-fork-rv-1-toolu_b/2", "round two"), capped("rc-other", "unnamed")];

	test("appends the text of each lead ref the task names, once each", () => {
		assert.equal(
			withNamedRefs(branch as any, "Fix rv-1 findings (result_fetch rc-fork-rv-1-toolu_a), then rc-fork-rv-1-toolu_b/2 and rc-fork-rv-1-toolu_a."),
			"Fix rv-1 findings (result_fetch rc-fork-rv-1-toolu_a), then rc-fork-rv-1-toolu_b/2 and rc-fork-rv-1-toolu_a.\n\nText of ref rc-fork-rv-1-toolu_a:\nreview findings\n\nText of ref rc-fork-rv-1-toolu_b/2:\nround two",
		);
	});

	test("leaves out refs the fork's copied session holds, and refs the lead does not have", () => {
		assert.equal(withNamedRefs(branch as any, "Read rc-fork-rv-1-toolu_a and rc-missing", [branch[0]] as any), "Read rc-fork-rv-1-toolu_a and rc-missing");
	});

	test("appends fold refs and cuts a long ref text", () => {
		const long = [capped("fold-c1", "x".repeat(NAMED_REF_MAX_CHARS + 5))];
		assert.equal(withNamedRefs(long as any, "Read fold-c1"), `Read fold-c1\n\nText of ref fold-c1:\n${"x".repeat(NAMED_REF_MAX_CHARS)}\n[cut at ${NAMED_REF_MAX_CHARS} of ${NAMED_REF_MAX_CHARS + 5} chars]`);
	});
});

describe("seedEntries after a compaction", () => {
	test("a warm fork gets the last compaction's kept entries, the compaction and what follows, not the history before", () => {
		const compaction = (id: string, firstKeptEntryId: string) => ({ type: "compaction", id, firstKeptEntryId, summary: id });
		const branch = [user("u0"), user("u1"), compaction("k1", "u1"), user("u2"), user("u3"), compaction("k2", "u3"), user("u4"), assistantCalling("a1", "c1")];
		assert.deepEqual(seedEntries(branch as any, "c1").map((entry) => entry.id), ["u3", "k2", "u4"]);
	});

	test("the lead's saved state from before the compaction stays in the chain ahead of the kept entries", () => {
		const saved = (id: string, customType: string, data: object = { hidden: [id] }) => ({ type: "custom", id, customType, data });
		const link = (parentId: string | null, entry: object) => ({ ...entry, parentId });
		const kept = { type: "message", id: "u2", message: { role: "toolResult", content: "[capped: 9 chars, ref rc-c9; result_fetch]" } };
		const branch = [
			link(null, saved("h1", "hide-tools")),
			link("h1", saved("t1", "hide-tools")),
			link("t1", saved("p1", "pending-asks", { action: "add", id: "a1", text: "still open" })),
			link("p1", saved("r1", "result-cap", { ref: "rc-c9", text: "kept result" })),
			link("r1", saved("r2", "result-cap", { ref: "rc-c1", text: "compacted result" })),
			link("r2", saved("x1", "context-fold", {})),
			link("x1", user("u1")),
			link("u1", kept),
			link("u2", { type: "compaction", id: "k1", firstKeptEntryId: "u2", summary: "k1" }),
			link("k1", assistantCalling("a1", "c1")),
		];
		const seed = seedEntries(branch as any, "c1") as any[];
		assert.deepEqual(seed.map((entry) => entry.id), ["h1", "t1", "p1", "r1", "u2", "k1"]);
		assert.deepEqual(seed.map((entry) => entry.parentId), [null, "h1", "t1", "p1", "r1", "u2"]);
	});

	test("the lead's tool loadout from before the compaction stays in the chain, so the fork restores the same tools", () => {
		const system = (id: string, tools: string[]) => ({ type: "message", id, message: { role: "system", content: "", toolsAdded: tools.map((name) => ({ name })) } });
		const branch = [system("s1", ["read", "bash"]), user("u1"), user("u2"), { type: "compaction", id: "k1", firstKeptEntryId: "u2", summary: "k1" }, system("s2", ["fork_resume"]), assistantCalling("a1", "c1")];
		const seed = seedEntries(branch as any, "c1") as any[];
		assert.deepEqual(seed.map((entry) => entry.id), ["s1", "u2", "k1", "s2"]);
		const systemMessages = seed.flatMap((entry) => (entry.type === "message" && entry.message.role === "system" ? [entry.message] : []));
		assert.deepEqual(getCurrentTools(systemMessages).map((tool) => tool.name), ["read", "bash", "fork_resume"]);
	});
});

describe("briefReason", () => {
	test("stops at the first word that would pass the length limit", () => {
		assert.equal(briefReason("the branch averyveryveryverylongbranchname was not pushed"), "the branch");
	});

	test("says the fork switched branch only when it left its branch", () => {
		assert.equal(briefReason("the worktree left fork/a for refs/heads/b"), "fork switched branch");
		assert.notEqual(briefReason("the worktree left out the contribute copies on main, and its commits could not be rebased onto main"), "fork switched branch");
	});
});

describe("resolveModel", () => {
	const agentDir = tempDir("fork-tiers");
	fs.mkdirSync(path.join(agentDir, "pi-context"));
	fs.writeFileSync(path.join(agentDir, "pi-context", "models.json"), JSON.stringify({ sol: "acme/sol-2", opus: "acme/opus" }));

	test("a tier resolves to its installed model, and a provider/id stays literal", () => {
		assert.equal(resolveModel("sol", agentDir), "acme/sol-2");
		assert.equal(resolveModel("other/sol:high", agentDir), "other/sol:high");
		assert.equal(resolveModel("sol:high", agentDir), "acme/sol-2:high");
	});

	test("an unknown tier fails, listing the valid tiers", () => {
		assert.throws(() => resolveModel("zeta", agentDir), /unknown model tier zeta: use provider\/id or one of opus, sol/);
	});

	test("the label names the tier and its model and says the worker shares no context", () => {
		assert.equal(coldLabel("x", "sol", "acme/sol-2"), "cold worker x on sol = acme/sol-2 (no shared context)");
		assert.equal(coldLabel("x", "acme/m", "acme/m"), "cold worker x on acme/m (no shared context)");
	});
});

describe("summarizeSession", () => {
	test("streams the summary through the model registry, so providers that extensions register are used", async () => {
		const model = { provider: "acme", id: "m", api: "acme-api", maxTokens: 1000, reasoning: false };
		const streamed: unknown[] = [];
		const modelRegistry = { streamSimple: (...args: unknown[]) => (streamed.push(args[0]), { result: async () => ({ role: "assistant", content: [{ type: "text", text: "SUMMARY" }], stopReason: "stop" }) }) };
		assert.equal(await summarizeSession({ model, modelRegistry } as any, [user("u1")] as any), "SUMMARY");
		assert.deepEqual(streamed, [model]);
	});

	test("passes the usage of the summary call to onUsage", async () => {
		const model = { provider: "acme", id: "m", api: "acme-api", maxTokens: 1000, reasoning: false };
		const usage = { input: 7, output: 3, cacheRead: 0, cacheWrite: 0, totalTokens: 10, cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0, total: 0.25 } };
		const modelRegistry = { streamSimple: () => ({ result: async () => ({ role: "assistant", content: [{ type: "text", text: "SUMMARY" }], stopReason: "stop", usage }) }) };
		const seen: unknown[] = [];
		await summarizeSession({ model, modelRegistry } as any, [user("u1")] as any, (used) => seen.push(used));
		assert.deepEqual(seen, [usage]);
	});
});

describe("coldArgs", () => {
	test("starts a worker with its own session directory, only the role's skills and the role card appended", () => {
		const role = { ...ROLES.reader, skills: ["alpha", "beta"] };
		assert.deepEqual(coldArgs(role, { model: "prov/mod:low", sessionDir: "/s", cardFile: "/c.md", skillsDir: "/skills" }), [
			"--mode", "rpc", "--session-dir", "/s", "--model", "prov/mod:low",
			"--no-skills", "--skill", "/skills/alpha", "--skill", "/skills/beta",
			"--append-system-prompt", "/c.md", "--no-mcp",
		]);
	});
});


describe("fork tool", () => {
	beforeEach(resetForks);

	test("writes the valid entries of the readMcp setting into the handshake", async () => {
		const good = { tool: "mcp__demo__exec", argsMatch: { command: "read .*" } };
		state.settings = { llmPrompts: { forks: { readMcp: [good, { tool: "mcp__demo__bad", argsMatch: { command: "(" } }] } } };
		const { tool } = await fork({ task: "STUB_INSPECT" });
		assert.deepEqual(JSON.parse(tool.content[0].text.split("\n")[0].replace(/^echo: /, "")).handshake.readMcp, [good]);
	});

	test("warns on stderr about dropped readMcp entries when there is no UI", async () => {
		state.settings = { llmPrompts: { forks: { readMcp: [{ tool: "mcp__demo__bad", argsMatch: { command: "(" } }] } } };
		const written: string[] = [];
		const original = process.stderr.write;
		process.stderr.write = ((chunk: string) => (written.push(String(chunk)), true)) as typeof process.stderr.write;
		try {
			await fork({ task: "STUB_INSPECT" });
		} finally {
			process.stderr.write = original;
		}
		assert.match(written.join(""), /pi-context: dropped invalid llmPrompts\.forks\.readMcp entries: .*mcp__demo__bad/);
	});

	test("starts a reader child on the seed with main's model, thinking level and directory", async () => {
		state.settings = { llmPrompts: { forks: { mcpProxy: false } } };
		const { tool } = await fork({ task: "STUB_INSPECT" });
		const seen = JSON.parse(tool.content[0].text.split("\n")[0].replace(/^echo: /, ""));
		assert.deepEqual(seen.args.slice(0, 2), ["--mode", "rpc"]);
		assert.deepEqual(seen.args.slice(4), ["--model", "prov/mod", "--thinking", "high"]);
		assert.equal(seen.cwd, process.cwd());
		assert.deepEqual(seen.handshake, { role: "reader", inherited: "r1", model: "prov/mod", thinking: "high", readMcp: [], section: "semble (codemode)" });
		assert.equal(seen.handshakeMode, 0o600);
		assert.equal(seen.seed[0].cwd, process.cwd());
		assert.notEqual(seen.seed[0].id, "main-id");
		assert.deepEqual(seen.seed.slice(1).map((entry: any) => entry.id), ["u1", "a1", "r1"]);
		assert.match(seen.prompt, /Do not call fork\. You are read-only[\s\S]*STUB_INSPECT$/);
	});

	describe("as a delegate", () => {
		const bridge = { socket: "/main/b.sock", activeTools: ["read", "fork", "mcp__semble__search"], tools: [{ name: "mcp__semble__search", description: "d", parameters: {}, exposure: "codemode" }] };
		const delegate = (role: string) => {
			const file = path.join(agentDir, `${role}-handshake.json`);
			fs.writeFileSync(file, JSON.stringify({ role, bridge }));
			return file;
		};
		const asRole = (role: string) => useEnv(() => ({ PI_CONTEXT_CHILD: delegate(role), PI_CONTEXT_ROLE: role }));

		describe("a team", () => {
			asRole("team");

			test("forks a member that calls main's MCP bridge directly and cannot fork", async () => {
				const { tool } = await fork({ task: "STUB_INSPECT" });
				const seen = JSON.parse(tool.content[0].text.split("\n")[0].replace(/^echo: /, ""));
				assert.equal(seen.handshake.role, "reader");
				assert.deepEqual(seen.handshake.bridge, { ...bridge, activeTools: ["read", "mcp__semble__search"] });
				assert.ok(seen.args.includes("--no-mcp"));
				assert.equal(seen.env.role, "reader");
				assert.equal((await start({ task: "x", role: "team" })).tool.message, "A team cannot start a team.");
			});
		});

		for (const role of ["reader", "writer"]) {
			describe(`a ${role}`, () => {
				asRole(role);

				test("cannot fork", async () => {
					const { tool, tools, ctx } = await start({ task: "STUB_INSPECT" });
					assert.equal(tool.message, "Only the top-level session or a team can fork.");
					for (const [name, params] of [["fork_cancel", { name: "x" }], ["fork_resume", { name: "x" }], ["fork_steer", { name: "x", message: "y" }]] as const) {
						await assert.rejects(tools[name].execute("c", params, undefined, undefined, ctx), /Only the top-level session or a team can/);
					}
				});
			});
		}
	});

	test("a warm fork over the token limit starts cold on main's model with a summary of the session", async () => {
		const { tool } = await fork({ task: "STUB_INSPECT" }, process.cwd(), undefined, undefined, WARM_FORK_MAX_TOKENS + 1);
		const seen = JSON.parse(tool.content[0].text.split("\n")[0].replace(/^echo: /, ""));
		assert.equal(seen.args[seen.args.indexOf("--model") + 1], "prov/mod:high");
		assert.equal(seen.seed, undefined);
		assert.match(seen.prompt, /SUMMARY OF MAIN[\s\S]*STUB_INSPECT$/);
		assert.equal(seen.env.mode, "cold");
		assert.match(tool.details.model, /prov\/mod:high/);
	});

	test("a fork with mode cold starts cold on main's model with a summary of the session", async () => {
		const { tool } = await fork({ task: "STUB_INSPECT", mode: "cold" });
		const seen = JSON.parse(tool.content[0].text.split("\n")[0].replace(/^echo: /, ""));
		assert.equal(seen.args[seen.args.indexOf("--model") + 1], "prov/mod:high");
		assert.equal(seen.seed, undefined);
		assert.match(seen.prompt, /SUMMARY OF MAIN[\s\S]*STUB_INSPECT$/);
		assert.equal(seen.env.mode, "cold");
		assert.equal((await start({ task: "STUB_INSPECT", name: "labelled", mode: "cold" })).tool.content[0].text, "started fork labelled cold on prov/mod:high with a summary (background)");
	});

	test("a fresh cold worker's start cost includes reading its stub", () => {
		const cost = { input: 3, cacheRead: 0.3, cacheWrite: 3.75 };
		const ctx = { model: { cost }, modelRegistry: { getAll: () => [], getAvailable: () => [], find: () => ({ cost }) } } as never;
		const withModel = freshStartCost(ctx, ROLES.reader, "t", "prov/mod");
		assert.ok(withModel !== undefined && withModel >= (35_000 * cost.cacheRead) / 1_000_000, "pays at least the stub read");
	});

	test("a fork without model or mode starts on the cheaper of a warm copy and a cold summary", async () => {
		const price = MODEL_COSTS.mod;
		assert.equal(startCosts(undefined, 1000, false), undefined);
		for (const writes of [false, true]) assert.ok(startCosts(price, 120_000, writes)!.warm < startCosts(price, 120_000, writes)!.cold);
		const [reader, writer] = [false, true].map((writes) => startCosts(price, 140_000, writes)!);
		assert.ok(reader.warm < reader.cold && writer.cold < writer.warm, "a writer's many follow-up calls make a large warm copy dearer than a cold summary");
		assert.deepEqual(startCosts({ input: 1, cacheRead: 1, cacheWrite: 0 }, 100_000, true), startCosts({ input: 1, cacheRead: 1, cacheWrite: 1 }, 100_000, true));
		const text = async (name: string, tokens: number) => (await start({ task: "STUB_INSPECT", name }, process.cwd(), undefined, undefined, tokens)).tool.content[0].text.split("\n")[0];
		assert.equal(await text("warmpick", 60_000), "started fork warmpick (background)");
		state.leadModel = "nowrite";
		assert.equal(await text("coldpick", 60_000), "started fork coldpick cold on prov/nowrite:high with a summary: cheaper than a copy (background)");
		state.leadModel = "noread";
		assert.equal(await text("noreadwarm", 30_000), "started fork noreadwarm (background)");
		assert.equal(await text("noreadcold", 60_000), "started fork noreadcold cold on prov/noread:high with a summary: cheaper than a copy (background)");
		state.leadModel = "unpriced";
		assert.equal(await text("unpricedwarm", 60_000), "started fork unpricedwarm (background)");
		assert.equal(await text("unpricedbig", 160_000), "started fork unpricedbig cold on prov/unpriced:high with a summary: context over 60000 tokens (background)");
	});

	test("a fork with mode cold and model or from is rejected", async () => {
		await fork({ task: "STUB_REPORT", name: "modesrc" });
		for (const other of [{ model: "prov/cheap" }, { from: "modesrc" }]) {
			assert.match(String((await fork({ task: "x", mode: "cold", ...other })).tool), /mode cold starts on your model: drop (model|from)/);
		}
	});

	test("a large fork returns before its summary is written, and forks of one snapshot share the summary call", async () => {
		let calls = 0;
		let written!: (summary: string) => void;
		const pending = new Promise<string>((resolve) => (written = resolve));
		const summarize = () => (calls++, pending);
		const { tool, launch, appended, sent } = await start({ task: "STUB_INSPECT", name: "big1" }, process.cwd(), undefined, undefined, WARM_FORK_MAX_TOKENS + 1, summarize);
		assert.equal(registryOf().all().find((run) => run.name === "big1")?.state, "running");
		const second = await launch({ task: "STUB_INSPECT", name: "big2" }, "call-id");
		written("SHARED SUMMARY");
		const [first, other] = await Promise.all([settle(tool, appended, sent), settle(second, appended, sent)]);
		assert.equal(calls, 1);
		for (const reply of [first, other]) assert.match(JSON.parse(reply.content[0].text.split("\n")[0].replace(/^echo: /, "")).prompt, /SHARED SUMMARY/);
	});

	test("a large fork called while every slot is held says it may wait for a slot once its summary is built", async () => {
		limit(1);
		const gate = path.join(agentDir, "gate-large-queue");
		const { launch } = await start({ task: `STUB_GATE:${gate}`, name: "hold" }, process.cwd(), undefined, undefined, WARM_FORK_MAX_TOKENS + 1);
		await new Promise((resolve) => setTimeout(resolve, 150));
		const queued = await launch({ task: "STUB_REPORT", name: "big" });
		assert.match(queued.content[0].text, /^started fork big cold on .* with a summary: context over 60000 tokens \(background\): no slot is free now, so it may wait for one once its summary is built/);
		fs.writeFileSync(gate, "");
		await eventually(() => registryOf().all().find((run) => run.name === "big")?.state === "done");
	});

	test("the fork that starts a summary call records its usage in its run files, and a fork sharing the call does not", async () => {
		let written!: (summary: string) => void;
		const pending = new Promise<string>((resolve) => (written = resolve));
		const usage = { input: 7, output: 3, cacheRead: 0, cacheWrite: 0, totalTokens: 10, cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0, total: 0.25 } };
		const summarize: Summarize = (_ctx, _entries, onUsage) => pending.then((text) => (onUsage?.(usage), text));
		const { tool, launch, appended, sent } = await start({ task: "STUB_INSPECT", name: "used1", mode: "cold" }, process.cwd(), undefined, undefined, undefined, summarize);
		const second = await launch({ task: "STUB_INSPECT", name: "used2", mode: "cold" }, "call-id");
		written("SUMMARY");
		const replies = await Promise.all([settle(tool, appended, sent), settle(second, appended, sent)]);
		const recorded = replies.map((reply) => JSON.parse(reply.content[0].text.split("\n")[0].replace(/^echo: /, "")).summaryUsage);
		assert.deepEqual(recorded, [usage, undefined]);
	});

	test("a large fork keeps running when its tool call aborts after it launched", async () => {
		const controller = new AbortController();
		const { tools, ctx } = await start({ task: "STUB_HANG", name: "biglate" }, process.cwd(), undefined, undefined, WARM_FORK_MAX_TOKENS + 1, undefined, controller.signal);
		await new Promise((resolve) => setTimeout(resolve, 200));
		controller.abort();
		assert.equal(registryOf().all().find((run) => run.name === "biglate")?.state, "running");
		await tools.fork_cancel.execute("c", { name: "biglate" }, undefined, undefined, ctx);
	});

	test("a large fork keeps building its summary when main's turn aborts after the tool returned", async () => {
		const controller = new AbortController();
		let written!: (summary: string) => void;
		const { tools, ctx, sent } = await start({ task: "STUB_INSPECT", name: "bigabort" }, process.cwd(), undefined, undefined, WARM_FORK_MAX_TOKENS + 1, () => new Promise<string>((resolve) => (written = resolve)), controller.signal);
		controller.abort();
		written("LATE");
		await eventually(() => sent.length > 0);
		assert.notEqual(registryOf().all().find((run) => run.name === "bigabort")?.state, "cancelled");
		await tools.fork_cancel.execute("c", { name: "bigabort" }, undefined, undefined, ctx).catch(() => undefined);
	});

	test("a large fork cancelled while its summary is written starts no child", async () => {
		let written!: (summary: string) => void;
		const { tools, ctx, sent } = await start({ task: "STUB_INSPECT", name: "bigcancel" }, process.cwd(), undefined, undefined, WARM_FORK_MAX_TOKENS + 1, () => new Promise<string>((resolve) => (written = resolve)));
		await tools.fork_cancel.execute("c", { name: "bigcancel" }, undefined, undefined, ctx);
		written("LATE");
		await new Promise((resolve) => setTimeout(resolve, 100));
		assert.equal(registryOf().all().find((run) => run.name === "bigcancel")?.state, "cancelled");
		assert.deepEqual(sent, []);
	});

	test("a warm fork at the token limit stays warm", async () => {
		const { tool } = await fork({ task: "STUB_INSPECT" }, process.cwd(), undefined, undefined, WARM_FORK_MAX_TOKENS);
		const seen = JSON.parse(tool.content[0].text.split("\n")[0].replace(/^echo: /, ""));
		assert.deepEqual(seen.seed.slice(1).map((entry: any) => entry.id), ["u1", "a1", "r1"]);
	});

	test("keeps the full reply by ref and records its outcome", async () => {
		const { tool, appended } = await fork({ task: "STUB_REPORT", name: "x" });
		assert.deepEqual(appended, [["result-cap", { ref: "rc-fork-x-call-id", text: "OUTCOME done ref:rc-fork-x\nbody line" }]]);
		assert.equal(tool.details.outcome, "done");
		assert.equal(tool.details.digest, "[fork x done] body line ref rc-fork-x-call-id\n0 forks still running.");
	});

	test("a reply call's arguments decide the outcome and the kept reply, whatever the text says", async () => {
		const { tool, appended } = await fork({ task: 'STUB_REPLY:{"outcome":"found-it","ref":"pr-1","verdict":"CLEAN","asks":["Which?"],"text":"ASK: an example"}', name: "replied" });
		assert.equal(tool.content[0].text, "OUTCOME found-it ref:pr-1\nVerdict: CLEAN\nASK: Which?\nASK: an example");
		assert.deepEqual(appended.filter(([type]) => type === "pending-asks"), []);
		assert.equal(tool.details.outcome, "found-it");
		const failed = await fork({ task: 'STUB_REPORT STUB_REPLY:{"outcome":"failed","ref":""}', name: "replyfailed" });
		assert.equal(failed.tool.details.outcome, "failed");
	});

	test("a finished cold worker keeps its files for a day after it finished, so its cost can be audited", async () => {
		await fork({ task: "STUB_REPORT", name: "swept", model: "prov/cheap" });
		const files = registryOf().all().find((run) => run.name === "swept")!.files!;
		assert.equal(fs.existsSync(path.join(files, "finished")), true);
		sweepFinished(path.join(agentDir, "pi-context"), Date.now() + LONG_CACHE_MS + 1);
		assert.equal(fs.existsSync(files), true);
		sweepFinished(path.join(agentDir, "pi-context"), Date.now() + KEEP_FINISHED_MS + 1);
		assert.equal(fs.existsSync(files), false);
	});

	test("keeps only child accounting entries in the usage store after the run files expire", async () => {
		await fork({ task: "STUB_REPORT", name: "kept" });
		const run = registryOf().all().find((entry) => entry.name === "kept")!;
		sweepFinished(path.join(agentDir, "pi-context"), Date.now() + KEEP_FINISHED_MS + 1);
		const copy = path.join(agentDir, "sessions", "pi-context", `kept-${run.id}.jsonl`);
		const header = JSON.parse(fs.readFileSync(copy, "utf8").trim());
		const archive = path.join(agentDir, "pi-context", "kept", `${header.piContextUsage.sourceHash}.jsonl`);
		assert.deepEqual(fs.readFileSync(archive, "utf8").trim().split("\n").slice(1).map((line) => JSON.parse(line).id), ["u1", "a1", "r1"]);
	});

	test("retention failure preserves the reply and full run without a sweep marker", async (t) => {
		const usage = path.join(agentDir, "sessions", "pi-context");
		const hidden = `${usage}-saved`;
		fs.renameSync(usage, hidden);
		fs.writeFileSync(usage, "not a directory");
		const warning = spyFor(t, () => vi.spyOn(console, "warn").mockImplementation(() => undefined));
		try {
			const { tool } = await fork({ task: "STUB_REPORT", name: "recovery" });
			assert.match(tool.content[0].text, /OUTCOME done/);
			const run = registryOf().all().find((entry) => entry.name === "recovery")!;
			assert.equal(fs.existsSync(path.join(run.files!, "seed.jsonl")), true);
			assert.equal(fs.existsSync(path.join(run.files!, "finished")), false);
			sweepFinished(path.join(agentDir, "pi-context"), Date.now() + KEEP_FINISHED_MS + 1);
			assert.equal(fs.existsSync(run.files!), true);
			assert.match(String(warning.mock.calls[0][0]), /keeping the full run for recovery/);
		} finally { fs.unlinkSync(usage); fs.renameSync(hidden, usage); }
	});

	test("tells the child its role, run id and permission parent session, and records the run with its outcome in the registry", async () => {
		const seen = JSON.parse((await fork({ task: "STUB_INSPECT", name: "inspect" })).tool.content[0].text.split("\n")[0].replace(/^echo: /, ""));
		assert.equal(seen.env.role, "reader");
		assert.equal(seen.env.mode, "warm");
		assert.equal(seen.env.worktree, undefined);
		assert.match(seen.env.runId, /^[0-9a-f]{8}$/);
		assert.equal(seen.env.permissionParent, "main-id");
		assert.equal(seen.env.membersFile, "");
		assert.equal(seen.env.cacheRetention, "short");
		assert.equal(registryOf().all().find((run) => run.id === seen.env.runId)?.state, "failed");
		await fork({ task: "STUB_REPORT", name: "reported" });
		await fork({ task: "STUB_CRASH", name: "crashed" });
		const byName = (name: string) => registryOf().all().find((run) => run.name === name)!;
		assert.deepEqual([byName("reported").state, byName("reported").outcome, byName("reported").ref], ["done", "done", "rc-fork-reported-call-id"]);
		assert.equal(byName("crashed").state, "failed");
		assert.equal(registryOf().live().length, 0);
		await fork({ task: "plain reply", name: "unreported" });
		assert.equal(byName("unreported").state, "failed");
	});

	describe("in a top-level session that inherited a permission parent", () => {
		useEnv({ PI_SUBAGENT_PARENT_SESSION: "outer-session" });

		test("names its own session as the child's permission parent", async () => {
			const seen = JSON.parse((await fork({ task: "STUB_INSPECT", name: "inherited" })).tool.content[0].text.split("\n")[0].replace(/^echo: /, ""));
			assert.equal(seen.env.permissionParent, "main-id");
		});
	});

	test("records the delegate's files directory and model in the registry", async () => {
		const seen = JSON.parse((await fork({ task: "STUB_INSPECT", name: "recorded", model: "prov/cheap" })).tool.content[0].text.split("\n")[0].replace(/^echo: /, ""));
		const run = registryOf().all().find((run) => run.name === "recorded")!;
		assert.deepEqual([run.files, run.model], [path.dirname(seen.args[seen.args.indexOf("--session-dir") + 1]), "prov/cheap"]);
		assert.equal(seen.env.mode, "cold");
	});

	test("a setup failure leaves no files and no bridge socket behind", async () => {
		const before = forkDirs();
		const failed = (await fork({ task: "hi", name: "setup" }, process.cwd(), { activeTools: [], allTools: undefined as never })).tool;
		assert.equal(failed.details.state, "failed");
		assert.match(failed.details.digest, /^\[fork setup failed\]/);
		assert.deepEqual(forkDirs().filter((dir) => !String(dir).includes("worktrees")), before);
	});

});
