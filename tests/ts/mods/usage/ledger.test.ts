import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { afterAll, test } from "vitest";
import { loadMod } from "../../mod-helpers.ts";

const home = fs.mkdtempSync(path.join(os.tmpdir(), "fai-ledger-"));
afterAll(() => fs.rmSync(home, { recursive: true }));
const ledgerFile = path.join(home, ".claude", "usage-ledger.jsonl");
fs.mkdirSync(path.dirname(ledgerFile));

const $ = {
	env: { get: async (name: string) => (name === "HOME" ? home : undefined) },
	clock: { now: async () => 1000 },
	process: { run: async (args: string[]) => ({ exitCode: 0, stdout: execFileSync(args[0], args.slice(1), { encoding: "utf8" }) }) },
};
const lines = () => fs.readFileSync(ledgerFile, "utf8").trim().split("\n").map((line) => JSON.parse(line));

test("each tool call of a session appends one record naming the session, the agent, the tool and any skill it reads", async () => {
	const mod = await loadMod("index.js");
	const call = async (payload: object) => {
		const before = fs.existsSync(ledgerFile) ? lines().length : 0;
		const results = await Promise.all(mod.fire("tool.call", $, payload, async () => "allowed"));
		assert.ok(results.includes("allowed"));
		while ((fs.existsSync(ledgerFile) ? lines().length : 0) === before) await new Promise((resolve) => setTimeout(resolve, 5));
	};
	await call({ tool: "Bash", command: "ls" });
	await call({ tool: "Read", file_path: "/x/skills/tdd/SKILL.md" });
	await call({ tool: "Skill", skill: "tdd" });
	await call({ tool: "Read", file_path: "/x/y.ts", agentId: "a1" });

	const [bash, read, skill, agent] = lines();
	assert.equal(typeof bash.session, "string");
	assert.deepEqual(bash, { ts: 1000, session: bash.session, role: "main", tool: "Bash" });
	assert.equal(read.skillPath, "/x/skills/tdd/SKILL.md");
	assert.equal(skill.skill, "tdd");
	assert.deepEqual([agent.role, agent.agentId, agent.skillPath, agent.session], ["subagent", "a1", undefined, bash.session]);
});
