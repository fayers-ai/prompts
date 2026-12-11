import assert from "node:assert/strict";
import { beforeEach, describe, test } from "node:test";
import { registryOf } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/registry.ts";
import { repeatNote } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/forks/steer/work-hint.ts";
import { addAsks } from "./work/asks.ts";
import { agentDir, fork, resetForks, start } from "./fork-harness.ts";
import { tempDir } from "./helpers.ts";

const run = (patch: object) => ({ name: "a", work: "k", outcome: "found-it", replyLine: "OUTCOME found-it ref:x", ...patch }) as any;

describe("repeat reply note", () => {
	beforeEach(resetForks);

	test("names the earlier found-it or blocked-on-user fork and its first reply line", () => {
		assert.equal(repeatNote([run({})], "k"), "Earlier fork a for k replied: OUTCOME found-it ref:x");
		assert.match(repeatNote([run({ outcome: "blocked-on-user" })], "k"), /^Earlier fork a for k/);
	});

	test("stays empty for another key, no key, another outcome or a stub", () => {
		assert.equal(repeatNote([run({})], "other"), "");
		assert.equal(repeatNote([run({})], undefined), "");
		assert.equal(repeatNote([run({ outcome: "done" })], "k"), "");
		assert.equal(repeatNote([run({ stub: "p" })], "k"), "");
	});

	test("a new fork for the same work key starts and its result carries the note", async () => {
		const cwd = addAsks(agentDir, tempDir("work-asks"), ["k"]);
		await fork({ task: "STUB_REPORT", name: "first" }, cwd);
		const earlier = registryOf().all().find((candidate) => candidate.name === "first")!;
		assert.equal(earlier.replyLine, "OUTCOME done ref:rc-fork-x");
		registryOf().update(earlier.id, { work: "k", outcome: "found-it", replyLine: "OUTCOME found-it ref:x" });
		const { tool: second } = await start({ task: "STUB_REPORT", name: "second", work: "k" }, cwd);
		assert.match(second.content[0].text, /started fork second/);
		assert.match(second.content[0].text, /Earlier fork first for k replied: OUTCOME found-it ref:x/);
	});
});
