import assert from "node:assert/strict";
import { test } from "node:test";
import { loadExtension, useEnv } from "./helpers.ts";

useEnv({ PI_CONTEXT_CHILD: undefined, PI_CONTEXT_ROLE: undefined });

test("pi-context registers no ghost_run tool", async () => {
	const ext = await loadExtension("pi-context/index", { ctx: { cwd: "/main" } });
	assert.ok("fork" in ext.tools);
	assert.ok(!("ghost_run" in ext.tools));
});
