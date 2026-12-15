import "./helpers.ts";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { beforeEach, describe, test } from "node:test";
import { registryOf } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/registry.ts";
import { agentDir, state, eventually, fork, resetForks, writeForks } from "./fork-harness.ts";
import { newRepo } from "./merge-helpers.ts";

describe("fork tool", () => {
	beforeEach(resetForks);

	describe("with the MCP proxy", () => {

		test("starts the child without MCP servers and describes main's tools and servers section in the handshake", async () => {
			const { tool } = await fork({ task: "STUB_INSPECT" });
			const seen = JSON.parse(tool.content[0].text.split("\n")[0].replace(/^echo: /, ""));
			assert.equal(seen.args.at(-1), "--no-mcp");
			assert.deepEqual(seen.handshake.bridge, { socket: seen.handshake.bridge.socket, activeTools: ["read", "codemode"], tools: [{ name: "mcp__semble__search", description: "d", parameters: {}, exposure: "codemode" }], section: "semble (codemode)" });
			assert.equal(seen.socketExists, true);
		});

		test("runs the child's MCP calls in main and reaches main's tool result", async () => {
			const { tool } = await fork({ task: "STUB_BRIDGE" });
			assert.match(tool.content[0].text, /^echo: ran mcp__semble__search {"query":"q"}/);
		});

		test("is on when the mcpProxy setting is unset", async () => {
			state.settings = {};
			const { tool } = await fork({ task: "STUB_INSPECT" });
			const seen = JSON.parse(tool.content[0].text.split("\n")[0].replace(/^echo: /, ""));
			assert.equal(seen.args.at(-1), "--no-mcp");
			assert.ok(seen.handshake.bridge);
		});

		test("leaves the child's own MCP servers on when the proxy is off", async () => {
			state.settings = { llmPrompts: { forks: { mcpProxy: false } } };
			const { tool } = await fork({ task: "STUB_INSPECT" });
			const seen = JSON.parse(tool.content[0].text.split("\n")[0].replace(/^echo: /, ""));
			assert.equal(seen.args.includes("--no-mcp"), false);
			assert.equal(seen.handshake.bridge, undefined);
			assert.equal(seen.handshake.section, "semble (codemode)");
		});

		test("gives a resumed warm fork the servers section of its first run", async () => {
			state.settings = { llmPrompts: { forks: { mcpProxy: false } } };
			const { tools, sent, appended, ctx } = await fork({ task: "STUB_REPORT", name: "again" });
			sent.length = 0;
			ctx.getSystemPrompt = () => "<mcp_servers>\nsemble (codemode): connected\n</mcp_servers>";
			await tools.fork_resume.execute("r", { name: "again", task: "STUB_INSPECT" }, undefined, undefined, ctx);
			await eventually(() => sent.length > 0);
			assert.equal(JSON.parse((appended.at(-1)![1] as { text: string }).text.replace(/^echo: /, "")).handshake.section, "semble (codemode)");
		});
	});

	describe("as a cold worker", () => {
		const seen = async (params: Record<string, unknown>, ...rest: [string?, any?]) => JSON.parse((await fork({ task: "STUB_INSPECT", model: "prov/cheap", ...params }, ...rest)).tool.content[0].text.split("\n")[0].replace(/^echo: /, ""));

		test("reaches main's MCP bridge when the mcpProxy setting is false", async () => {
			state.settings = { llmPrompts: { forks: { mcpProxy: false } } };
			const started = await seen({});
			assert.ok(started.handshake.bridge.socket);
			assert.ok(started.args.includes("--no-mcp"));
		});
	});

	describe("with an agent type", () => {
		const variants = { worker: { haiku: { model: "prov/haiku", efforts: { low: "low", high: "high" } }, sonnet: { model: "sonnet", efforts: { medium: "medium" } } }, reasoner: { opus: { model: "prov/opus", efforts: { high: "high", xhigh: "xhigh" } } } };
		beforeEach(() => {
			fs.writeFileSync(path.join(agentDir, "agent-role-variants.json"), JSON.stringify(variants));
			fs.mkdirSync(path.join(agentDir, "agents"), { recursive: true });
			fs.writeFileSync(path.join(agentDir, "agents", "worker.md"), '---\nname: worker\nexcludeTools: ["agent"]\n---\n');
			fs.writeFileSync(path.join(agentDir, "agents", "reasoner.md"), '---\nname: reasoner\nexcludeTools: ["agent", "write", "edit"]\n---\n');
		});

		test("lists the installed role@alias pairs in the agent parameter description", async () => {
			const { tools } = await fork({ task: "STUB_REPORT", agent: "worker" });
			assert.match(tools.fork.parameters.properties.agent.description, /Installed: worker@haiku\|sonnet, reasoner@opus\./);
		});

		const started = async (agent: string, params: Record<string, unknown> = {}) => {
			const name = `typed-${registryOf().all().length}`;
			await fork({ task: "STUB_REPORT", name, agent, target: agentDir, ...params });
			const run = registryOf().all().find((run) => run.name === name)!;
			return [run.model, run.role, run.agent];
		};
		const refused = async (params: Record<string, unknown>) => String((await fork({ task: "hi", name: "typed", ...params })).tool);

		test("starts the first alias and effort of a role, as a writer when the role may write", async () => {
			assert.deepEqual(await started("worker"), ["prov/haiku:low", "writer", "worker"]);
		});

		test("starts the named alias and effort, as a reader when the role excludes write", async () => {
			assert.deepEqual(await started("reasoner@opus:xhigh"), ["prov/opus:xhigh", "reader", "reasoner"]);
			assert.deepEqual(await started("worker@sonnet", { role: "writer" }), ["prov/claude-sonnet-5-5:medium", "writer", "worker"]);
		});

		test("resolves role@low, role@mid and role@deep to the level's model and effort", async () => {
			fs.writeFileSync(path.join(agentDir, "agent-role-variants.json"), JSON.stringify({ worker: { haiku: { model: "prov/haiku", efforts: { low: "low", medium: "medium" } }, sonnet: { model: "prov/sonnet", efforts: { medium: "medium" } }, opus: { model: "prov/opus", efforts: { high: "high" } } } }));
			assert.deepEqual(await started("worker@low"), ["prov/haiku:medium", "writer", "worker"]);
			assert.deepEqual(await started("worker@mid"), ["prov/sonnet:medium", "writer", "worker"]);
			assert.deepEqual(await started("worker@deep"), ["prov/opus:high", "writer", "worker"]);
		});

		test("an explicit role overrides the role of the agent type", async () => {
			assert.deepEqual(await started("worker@haiku:high", { role: "reader" }), ["prov/haiku:high", "reader", "worker"]);
		});

		test("a writer with no agent or model starts as a cold worker@sonnet", async () => {
			const name = `typed-${registryOf().all().length}`;
			await fork({ task: "STUB_REPORT", name, role: "writer", target: agentDir });
			const run = registryOf().all().find((run) => run.name === name)!;
			assert.deepEqual([run.model, run.role, run.agent], ["prov/claude-sonnet-5-5:medium", "writer", "worker"]);
		});

		test("a writer started by a team coordinator also starts as a cold worker@sonnet", async () => {
			const handshake = path.join(agentDir, "team-handshake.json");
			fs.writeFileSync(handshake, JSON.stringify({ role: "team" }));
			Object.assign(process.env, { PI_CONTEXT_CHILD: handshake, PI_CONTEXT_ROLE: "team" });
			try {
				await fork({ task: "STUB_REPORT", name: "teamed", role: "writer" }, newRepo());
			} finally {
				delete process.env.PI_CONTEXT_CHILD;
				delete process.env.PI_CONTEXT_ROLE;
			}
			const run = registryOf().all().find((run) => run.name === "teamed")!;
			assert.deepEqual([run.model, run.role, run.agent], ["prov/claude-sonnet-5-5:medium", "writer", "worker"]);
		});

		test("refuses a team or writer fork with no agent, model or from, naming the tiers", async () => {
			writeForks({ requireTier: true });
			for (const params of [{ role: "team" }, { role: "writer", mode: "cold" }]) {
				assert.match(await refused(params), /worker@haiku for exact lookups, worker@sonnet for mechanical work, reasoner@opus for reasoning/);
			}
		});

		test("refuses a writer on a judgment tier without a reason, naming the cheaper tiers", async () => {
			writeForks({ requireTier: true });
			for (const params of [{ agent: "reasoner@opus", role: "writer" }, { model: "opus", role: "writer" }]) {
				assert.match(await refused(params), /needs a short reason.*worker@haiku for exact lookups, worker@sonnet for mechanical work/);
			}
		});

		test("refuses a team on a judgment tier without a reason, and starts one with a reason", async () => {
			writeForks({ requireTier: true });
			for (const params of [{ agent: "reasoner@opus", role: "team" }, { model: "opus", role: "team" }]) {
				assert.match(await refused(params), /a team fork on a judgment tier needs a short reason.*worker@sonnet for mechanical work/);
			}
			assert.deepEqual(await started("reasoner@opus", { role: "team", reason: "design across three repos" }), ["prov/opus:high", "team", "reasoner"]);
		});

		test("starts a writer on a judgment tier with a reason, and a reader on one without", async () => {
			writeForks({ requireTier: true });
			assert.deepEqual(await started("reasoner@opus", { role: "writer", reason: "root cause across two services" }), ["prov/opus:high", "writer", "reasoner"]);
			assert.deepEqual(await started("reasoner@opus"), ["prov/opus:high", "reader", "reasoner"]);
			assert.deepEqual(await started("worker@sonnet", { role: "writer" }), ["prov/claude-sonnet-5-5:medium", "writer", "worker"]);
		});

		test("still starts a reader with no agent, and a team fork that names an agent", async () => {
			writeForks({ requireTier: true });
			await fork({ task: "STUB_REPORT", name: "warm-reader", target: agentDir });
			assert.ok(registryOf().all().some((run) => run.name === "warm-reader"));
			assert.deepEqual(await started("worker@haiku", { role: "team" }), ["prov/haiku:low", "team", "worker"]);
		});

		test("starts a team fork with no agent once forks.requireTier is off", async () => {
			await fork({ task: "STUB_REPORT", name: "free-team", role: "team", target: agentDir });
			assert.ok(registryOf().all().some((run) => run.name === "free-team"));
		});

		test("refuses agent with model or from, and an unknown role, alias or effort", async () => {
			assert.match(await refused({ agent: "worker", model: "prov/cheap" }), /agent picks the model: drop model/);
			assert.match(await refused({ agent: "worker", from: "x" }), /agent picks the model: drop from/);
			assert.match(await refused({ agent: "worker", mode: "cold" }), /agent picks the model: drop mode/);
			assert.match(await refused({ agent: "nope" }), /unknown agent nope: use one of worker, reasoner/);
			assert.match(await refused({ agent: "worker@nope" }), /unknown alias nope for worker: use one of haiku, sonnet/);
			assert.match(await refused({ agent: "worker@opus" }), /unknown alias opus for worker: use one of haiku, sonnet\. Also with alias opus: reasoner\. Add role writer to run reasoner@opus as a writer/);
			assert.match(await refused({ agent: "worker@haiku:max" }), /unknown effort max for worker@haiku: use one of low, high/);
		});

		test("refuses when the variants file is missing", async () => {
			fs.rmSync(path.join(agentDir, "agent-role-variants.json"));
			assert.match(await refused({ agent: "worker" }), /agent-role-variants\.json.*fai-prompts update/);
		});

		test("refuses when the role's agent file is missing", async () => {
			fs.rmSync(path.join(agentDir, "agents", "worker.md"));
			assert.match(await refused({ agent: "worker" }), /agents\/worker\.md.*fai-prompts update/);
		});

		test("loads the skills the agent file lists, from the skills directory or an installed package", async () => {
			const packaged = path.join(agentDir, "npm", "node_modules", "@s", "p", "skills", "pi-processes");
			for (const dir of [path.join(agentDir, "skills", "tdd"), packaged]) {
				fs.mkdirSync(dir, { recursive: true });
				fs.writeFileSync(path.join(dir, "SKILL.md"), `---\nname: ${path.basename(dir)}\ndescription: d\n---\n`);
			}
			fs.writeFileSync(path.join(agentDir, "agents", "worker.md"), '---\nname: worker\nexcludeTools: ["agent"]\nskills: ["tdd", "pi-processes", "gone"]\n---\n');
			const { tool } = await fork({ task: "STUB_INSPECT", agent: "worker", target: agentDir });
			const { args } = JSON.parse(tool.content[0].text.split("\n")[0].replace(/^echo: /, ""));
			const skills = args.flatMap((arg: string, i: number) => (args[i - 1] === "--skill" ? [fs.realpathSync(arg)] : []));
			assert.deepEqual(skills, [fs.realpathSync(path.join(agentDir, "skills", "tdd")), fs.realpathSync(packaged)]);
		});

		test("refuses when the role's agent file has no excludeTools line", async () => {
			fs.writeFileSync(path.join(agentDir, "agents", "worker.md"), "---\nname: worker\n---\n");
			assert.match(await refused({ agent: "worker" }), /excludeTools line in agents\/worker\.md.*fai-prompts update/);
		});
	});

});
