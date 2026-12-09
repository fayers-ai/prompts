import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { test } from "node:test";
import { useEnv } from "../helpers.ts";
import { load } from "./helpers.ts";

useEnv({ PI_CONTEXT_CHILD: undefined });

test("the cap comes from the projects entry of forks.json that holds the cwd", async () => {
	const { work, agentDir, cwd, lastWidget } = await load(1);
	fs.writeFileSync(path.join(agentDir, "pi-context", "forks.json"), JSON.stringify({ maxWork: 1, projects: { [fs.realpathSync(cwd)]: { maxWork: 2 } } }));
	await work({ action: "add", key: "a", text: "fix a" });
	assert.match(await work({ action: "add", key: "b", text: "fix b" }), /2\/2/);
	assert.match(lastWidget()?.join("\n") ?? "", /Work \u00b7 2\/2/);
});

test("the panel renders after a reload makes the captured context stale", async () => {
	const { work, ctx, lastWidget } = await load(2);
	await work({ action: "add", key: "a", text: "fix a" });
	const stale = { get: () => assert.fail("This extension ctx is stale after session replacement or reload.") };
	Object.defineProperties(ctx, { cwd: stale, sessionManager: stale });
	assert.match(lastWidget()?.join("\n") ?? "", /Work \u00b7 1\/2/);
});
