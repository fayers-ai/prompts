import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { describe, test } from "vitest";
import { openAskFor } from "../../../../src/llm_prompts/prompts/pi/extensions/pi-context/work/discover/dedupe.ts";
import { addDiscovered } from "../../../../src/llm_prompts/prompts/pi/extensions/pi-context/work/discover/add.ts";
import { fileOf, readFile } from "../../../../src/llm_prompts/prompts/pi/extensions/pi-context/work/store.ts";
import { tempDir, useEnv } from "../../helpers.ts";
import { load } from "../helpers.ts";

describe("work discovery", () => {
	const bin = tempDir("work-discover-bin");
	const out = JSON.stringify({ prs: [{ repo: "acme/widgets", number: 5, url: "u", title: "Fix five" }, { repo: "acme/widgets", number: 6, url: "u", title: "Fix six" }] });
	fs.writeFileSync(path.join(bin, "fai-prompts"), `#!/bin/sh\necho '${out}'\n`, { mode: 0o755 });
	useEnv(() => ({ PATH: `${bin}${path.delimiter}${process.env.PATH}` }));

	test("openAskFor finds the open ask of another session that links the ref", async () => {
		const { cwd, ctxFor } = await load();
		fs.mkdirSync(path.dirname(fileOf(cwd, "other")), { recursive: true });
		fs.writeFileSync(fileOf(cwd, "other"), JSON.stringify({ pid: 1, rows: [{ key: "x", text: "x", status: "doing", at: 1, links: [{ ref: "acme/widgets#5", kind: "pr" }] }, { key: "y", text: "y", status: "done", at: 1, links: [{ ref: "acme/widgets#6", kind: "pr" }] }] }));
		void ctxFor;
		assert.equal(openAskFor(cwd, "acme/widgets#5")?.key, "x");
		assert.equal(openAskFor(cwd, "acme/widgets#6"), undefined);
	});

	test("addDiscovered adds a waiting ask per PR no open ask links, once", async () => {
		const { cwd } = await load();
		fs.mkdirSync(path.dirname(fileOf(cwd, "other")), { recursive: true });
		fs.writeFileSync(fileOf(cwd, "other"), JSON.stringify({ pid: 1, rows: [{ key: "x", text: "x", status: "doing", at: 1, links: [{ ref: "acme/widgets#5", kind: "pr" }] }] }));
		const file = fileOf(cwd, "s1");
		execFileSync("git", ["init", "-q"], { cwd });
		execFileSync("git", ["remote", "add", "origin", "https://github.com/acme/widgets.git"], { cwd });
		assert.equal(await addDiscovered(cwd, file), true);
		assert.equal(await addDiscovered(cwd, file), false);
		const rows = readFile(file).rows;
		assert.deepEqual(rows.map((row) => [row.key, row.status, row.on, row.discovered]), [["pr-widgets-6", "waiting", "pr", true]]);
	});

	test("addDiscovered adds only PRs of the cwd repo, and none outside a checkout", async () => {
		const { cwd } = await load();
		const file = fileOf(cwd, "s2");
		assert.equal(await addDiscovered(cwd, file), false);
		execFileSync("git", ["init", "-q"], { cwd });
		execFileSync("git", ["remote", "add", "origin", "git@github.com:acme/other.git"], { cwd });
		assert.equal(await addDiscovered(cwd, file), false);
		assert.deepEqual(readFile(file).rows, []);
	});

	test("addDiscovered skips the keys dropped this session", async () => {
		const { cwd } = await load();
		const file = fileOf(cwd, "s3");
		execFileSync("git", ["init", "-q"], { cwd });
		execFileSync("git", ["remote", "add", "origin", "https://github.com/acme/widgets.git"], { cwd });
		assert.equal(await addDiscovered(cwd, file, undefined, new Set(["pr-widgets-5"])), true);
		assert.deepEqual(readFile(file).rows.map((row) => row.key), ["pr-widgets-6"]);
	});
});
