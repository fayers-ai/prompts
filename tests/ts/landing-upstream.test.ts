import assert from "node:assert/strict";
import { test } from "node:test";
import { upstreamOf } from "../../src/llm_prompts/prompts/pi/extensions/core/landing.js";

const runWith = (refs: Record<string, string>) => async (_cwd: string, args: string[]) => {
	const ref = args.find((a) => a.startsWith("refs/remotes/")) ?? "";
	const hit = args[0] === "symbolic-ref" ? refs[ref] : refs[ref.replace(/\^\{commit\}$/, "")] === undefined ? undefined : "x";
	return hit === undefined ? { code: 1, out: "" } : { code: 0, out: `${hit}\n` };
};

test("a repo whose origin/HEAD names a non-main default branch lands against it", async () => {
	assert.equal(await upstreamOf(runWith({ "refs/remotes/origin/HEAD": "origin/trunk" }), "/r"), "origin/trunk");
});

test("without origin/HEAD, the first existing of main, mainline and master wins, else main", async () => {
	assert.equal(await upstreamOf(runWith({ "refs/remotes/origin/master": "x" }), "/r"), "origin/master");
	assert.equal(await upstreamOf(runWith({}), "/r"), "origin/main");
});
