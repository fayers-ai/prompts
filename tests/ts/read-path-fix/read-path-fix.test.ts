import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, describe, test } from "vitest";
import { SHELL_CWD_KEY } from "../../../src/llm_prompts/prompts/pi/extensions/llm-prompts/shell/bash-cwd.ts";
import { loadExtension } from "../helpers.ts";

const saved = process.env.TMPDIR;
afterEach(() => {
	if (saved === undefined) delete process.env.TMPDIR;
	else process.env.TMPDIR = saved;
});

const run = async (path: string, toolName = "read", cwd = "/") => {
	const ext = await loadExtension("read-path-fix/index");
	const event = { toolName, input: { path } as Record<string, unknown> };
	await ext.fire("tool_call", event, { cwd } as never);
	return event.input.path;
};
const blocked = async (path: string) => {
	const ext = await loadExtension("read-path-fix/index");
	return ext.fire("tool_call", { toolName: "read", input: { path } }, { cwd: "/" } as never);
};
const file = (dir: string, rel: string) => {
	const path = join(dir, rel);
	mkdirSync(join(path, ".."), { recursive: true });
	writeFileSync(path, "x");
	return path;
};

describe("read-path-fix", () => {
	test("collapses a repeated leading directory prefix", async () => {
		const root = mkdtempSync(join(tmpdir(), "rpf-"));
		const real = file(root, "wt/src/x.ts");
		assert.equal(await run(join(root, "wt", root, "wt/src/x.ts")), real);
	});
	test("leaves an existing path alone", async () => {
		const root = mkdtempSync(join(tmpdir(), "rpf-"));
		const real = file(root, "a.ts");
		assert.equal(await run(real), real);
	});
	test("leaves a missing path alone", async () => {
		assert.equal(await run("/nope/nope/x.ts"), "/nope/nope/x.ts");
	});
	test("expands a leading TMPDIR variable", async () => {
		const root = mkdtempSync(join(tmpdir(), "rpf-"));
		process.env.TMPDIR = root;
		const real = file(root, "f.txt");
		assert.equal(await run("$TMPDIR/f.txt"), real);
		assert.equal(await run("${TMPDIR}/f.txt"), real);
	});
	test("ignores other tools", async () => {
		assert.equal(await run("$TMPDIR/f.txt", "grep"), "$TMPDIR/f.txt");
	});
	test("collapses a repeat from a relative path under a cd'd shell cwd", async () => {
		const root = mkdtempSync(join(tmpdir(), "rpf-"));
		const real = file(root, "packages/h/src/h/config.py");
		const cwd = join(root, "packages/h/src/h");
		assert.equal(await run("packages/h/src/h/config.py", "read", cwd), real);
	});
	test("collapses a repeat in the middle of an absolute path", async () => {
		const root = mkdtempSync(join(tmpdir(), "rpf-"));
		const real = file(root, "a/b/c/x.ts");
		assert.equal(await run(join(root, "a/b/a/b/c/x.ts")), real);
	});
	test("expands a leading ~", async () => {
		const home = mkdtempSync(join(tmpdir(), "rpf-"));
		const savedHome = process.env.HOME;
		process.env.HOME = home;
		try {
			file(home, "n.txt");
			assert.equal(await run("~/n.txt"), join(home, "n.txt"));
		} finally {
			process.env.HOME = savedHome;
		}
	});
	test("blocks a $TMPDIR path when TMPDIR is unset", async () => {
		delete process.env.TMPDIR;
		const result = await blocked("$TMPDIR/none.txt");
		assert.equal(result?.block, true);
	});
	test("rewrites a missing $TMPDIR path to the expanded path", async () => {
		const root = mkdtempSync(join(tmpdir(), "rpf-"));
		process.env.TMPDIR = root;
		assert.equal(await run("$TMPDIR/none.txt"), join(root, "none.txt"));
	});
	test("normalises an absolute path with dot segments", async () => {
		const root = mkdtempSync(join(tmpdir(), "rpf-"));
		const real = file(root, "a/x.ts");
		assert.equal(await run(`${root}/a/b/../x.ts`), real);
	});
	test("uses the shell cwd global rather than ctx.cwd", async () => {
		const root = mkdtempSync(join(tmpdir(), "rpf-"));
		const real = file(root, "p/q/q/x.ts");
		const g = globalThis as Record<symbol, unknown>;
		g[SHELL_CWD_KEY] = () => join(root, "p/q");
		try {
			assert.equal(await run("q/x.ts", "read", "/"), real);
		} finally {
			delete g[SHELL_CWD_KEY];
		}
	});
});
