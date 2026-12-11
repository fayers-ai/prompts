import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { test } from "node:test";
import { tempDir, useEnv } from "../helpers.ts";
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

test("concurrent adds both persist and both count toward the cap", async () => {
	const bin = tempDir("work-cap-bin");
	fs.writeFileSync(path.join(bin, "gh"), '#!/bin/sh\nsleep 0.2\necho "https://github.com/acme/widgets/issues/${2##*/}"\n', { mode: 0o755 });
	fs.writeFileSync(path.join(bin, "llm-prompts"), "#!/bin/sh\nexit 124\n", { mode: 0o755 });
	const restore = process.env.PATH;
	process.env.PATH = `${bin}${path.delimiter}${restore}`;
	try {
		const { work } = await load(3);
		const replies = await Promise.all(["a", "b"].map((key, index) => work({ action: "add", key, text: `fix ${key}`, ref: `acme/widgets#${index + 1}` })));
		assert.deepEqual(replies.map((reply) => reply.match(/\(\d\/3\)/)?.[0]).sort(), ["(1/3)", "(2/3)"]);
		assert.match(await work({ action: "list" }), /a: fix a[\s\S]*b: fix b/);
	} finally {
		process.env.PATH = restore;
	}
});
