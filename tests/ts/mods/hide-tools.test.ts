import assert from "node:assert/strict";
import { test } from "node:test";
import { loadMod } from "../mod-helpers.ts";

/** Asks one session of the mod, whose drawing surface `surface` returns at each offer, whether each tool is offered. */
async function offered(surface: () => object | null, tools: string[]) {
	const mod = await loadMod("hide-tools.js");
	const $ = { session: { surface: async () => surface() } };
	const results: boolean[] = [];
	for (const tool of tools) results.push(((await Promise.all(mod.fire("tool.offer", $, { tool }, async () => ({ isOffered: true }))))[0] as { isOffered: boolean }).isOffered);
	return results;
}

const TOOLS = ["AskUserQuestion", "mcp__fai__asks", "Bash"];

test("a session nothing draws is not offered the tools that wait on a user", async () => {
	assert.deepEqual(await offered(() => null, TOOLS), [false, false, true]);
});

test("a session with a surface is offered every tool", async () => {
	assert.deepEqual(await offered(() => ({ id: "tui" }), TOOLS), [true, true, true]);
});

test("a session offers the tools again once a surface attaches", async () => {
	const surfaces = [null, { id: "vscode" }];
	assert.deepEqual(await offered(() => surfaces.shift() ?? null, ["AskUserQuestion", "AskUserQuestion"]), [false, true]);
});
