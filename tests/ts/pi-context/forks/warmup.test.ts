import "../../helpers.ts";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { beforeEach, test } from "node:test";
import { registryOf } from "../../../../src/llm_prompts/prompts/pi/extensions/pi-context/registry.ts";
import { LEAD_PREFIX_FILE } from "../../../../src/llm_prompts/prompts/pi/extensions/pi-context/bridge.ts";
import { agentDir, eventually, start, resetForks } from "../../fork-harness.ts";

beforeEach(resetForks);

const runNamed = (name: string) => registryOf().all().find((run) => run.name === name)!;

test("forks resumed on one expired shared prefix send their first requests one after another", async () => {
	const { tools, ctx } = await start({ task: "STUB_REPORT", name: "a" });
	await tools.fork.execute("call-2", { task: "STUB_REPORT", name: "b" }, undefined, undefined, ctx);
	await eventually(() => runNamed("a").state === "done" && runNamed("b").state === "done");
	const prefix = JSON.stringify({ system: [{ type: "text", text: "main system" }], tools: [{ name: "read", input_schema: {} }] });
	for (const run of [runNamed("a"), runNamed("b")]) {
		fs.writeFileSync(path.join(run.files!, LEAD_PREFIX_FILE), prefix);
		registryOf().update(run.id, { lastRequestAt: 0 });
	}
	const log = path.join(agentDir, "resume.log");
	process.env.STUB_LOG = log;
	try {
		await tools.fork_resume.execute("r1", { name: "a", task: "STUB_REPORT" }, undefined, undefined, ctx);
		await tools.fork_resume.execute("r2", { name: "b", task: "STUB_REPORT" }, undefined, undefined, ctx);
		await eventually(() => runNamed("a").state === "done" && runNamed("b").state === "done" && (fs.readFileSync(log, "utf8").match(/\n/g)?.length ?? 0) >= 4);
	} finally {
		delete process.env.STUB_LOG;
	}
	const [first, firstEnd, second] = fs.readFileSync(log, "utf8").trim().split("\n").map((line) => line.split(" "));
	assert.deepEqual([firstEnd, second[1]], [[first[0], "message_end"], "prompt"]);
	assert.notEqual(second[0], first[0]);
});
