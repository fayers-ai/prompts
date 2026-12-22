import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { describe, test } from "vitest";
import { openAskFor } from "../../../../src/llm_prompts/prompts/pi/extensions/pi-context/work/discover/dedupe.ts";
import { addDiscovered } from "../../../../src/llm_prompts/prompts/pi/extensions/pi-context/work/discover/add.ts";
import { fileOf, readFile, repoDir } from "../../../../src/llm_prompts/prompts/pi/extensions/pi-context/work/store.ts";
import { dropSkip } from "../../../../src/llm_prompts/prompts/pi/extensions/pi-context/work/discover/skip.ts";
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

describe("issue discovery", () => {
	const bin = tempDir("work-discover-issues-bin");
	const issue = (number: number) => ({ repo: "acme/widgets", number, url: "u", title: `Issue ${number}`, createdAt: "2026-01-01", score: 10 - number });
	const out = JSON.stringify({ prs: [], issues: [issue(1), issue(2), issue(3), { ...issue(4), repo: "acme/other" }] });
	fs.writeFileSync(path.join(bin, "fai-prompts"), `#!/bin/sh\necho '${out}'\n`, { mode: 0o755 });
	useEnv(() => ({ PATH: `${bin}${path.delimiter}${process.env.PATH}` }));

	const repoOf = async (session: string) => {
		const { cwd } = await load();
		execFileSync("git", ["init", "-q"], { cwd });
		execFileSync("git", ["remote", "add", "origin", "https://github.com/acme/widgets.git"], { cwd });
		return { cwd, file: fileOf(cwd, session) };
	};

	test("adds queued asks for issues, best first, skipping one an open ask links", async () => {
		const { cwd, file } = await repoOf("i1");
		fs.mkdirSync(path.dirname(fileOf(cwd, "other")), { recursive: true });
		fs.writeFileSync(fileOf(cwd, "other"), JSON.stringify({ pid: 1, rows: [{ key: "x", text: "x", status: "doing", at: 1, links: [{ ref: "acme/widgets#1", kind: "issue" }] }] }));
		assert.equal(await addDiscovered(cwd, file), true);
		assert.deepEqual(readFile(file).rows.map((row) => [row.key, row.status, row.discovered]), [["issue-widgets-2", "queued", true], ["issue-widgets-3", "queued", true]]);
	});

	test("max_discovered caps the queued issue asks, and 0 turns it off", async () => {
		const { cwd, file } = await repoOf("i2");
		assert.equal(await addDiscovered(cwd, file, undefined, undefined, 2), true);
		assert.deepEqual(readFile(file).rows.map((row) => row.key), ["issue-widgets-1", "issue-widgets-2"]);
		assert.equal(await addDiscovered(cwd, file, undefined, undefined, 2), false);
		const none = await repoOf("i3");
		assert.equal(await addDiscovered(none.cwd, none.file, undefined, undefined, 0), false);
	});
});

describe("discovery skip list", () => {
	const bin = tempDir("work-skip-bin");
	const out = JSON.stringify({ prs: [{ repo: "acme/widgets", number: 5, url: "u", title: "Fix five", updatedAt: "2026-03-01T00:00:00Z" }, { repo: "acme/widgets", number: 6, url: "u", title: "Fix six", updatedAt: "2026-01-01T00:00:00Z" }] });
	fs.writeFileSync(path.join(bin, "fai-prompts"), `#!/bin/sh\necho '${out}'\n`, { mode: 0o755 });
	fs.writeFileSync(path.join(bin, "gh"), "#!/bin/sh\necho ok\n", { mode: 0o755 });
	useEnv(() => ({ PATH: `${bin}${path.delimiter}${process.env.PATH}` }));

	test("an item dropped earlier is offered again only when updated after the drop", async () => {
		const { cwd } = await load();
		execFileSync("git", ["init", "-q"], { cwd });
		execFileSync("git", ["remote", "add", "origin", "https://github.com/acme/widgets.git"], { cwd });
		fs.mkdirSync(repoDir(cwd), { recursive: true });
		fs.writeFileSync(path.join(repoDir(cwd), "discover-skip.json"), JSON.stringify({ "acme/widgets#5": "2026-02-01T00:00:00Z", "acme/widgets#6": "2026-02-01T00:00:00Z" }));
		const file = fileOf(cwd, "s1");
		await addDiscovered(cwd, file);
		assert.deepEqual(readFile(file).rows.map((row) => row.key), ["pr-widgets-5"]);
	});

	test("dropSkip records the drop time under the ref", async () => {
		const { cwd } = await load();
		dropSkip(cwd, "acme/widgets#7", Date.parse("2026-02-01T00:00:00Z"));
		assert.deepEqual(JSON.parse(fs.readFileSync(path.join(repoDir(cwd), "discover-skip.json"), "utf8")), { "acme/widgets#7": "2026-02-01T00:00:00.000Z" });
	});

	test("work drop of a discovered ask skips its discovered ref after a link reorder", async () => {
		const { cwd, work } = await load();
		execFileSync("git", ["init", "-q"], { cwd });
		execFileSync("git", ["remote", "add", "origin", "https://github.com/acme/widgets.git"], { cwd });
		const file = fileOf(cwd, "s1");
		await addDiscovered(cwd, file);
		await work({ action: "link", key: "pr-widgets-5", ref: "acme/widgets#99", kind: "issue" });
		await work({ action: "unlink", key: "pr-widgets-5", ref: "acme/widgets#5" });
		await work({ action: "link", key: "pr-widgets-5", ref: "acme/widgets#5", kind: "pr" });
		await work({ action: "drop", key: "pr-widgets-5" });
		assert.deepEqual(Object.keys(JSON.parse(fs.readFileSync(path.join(repoDir(cwd), "discover-skip.json"), "utf8"))), ["acme/widgets#5"]);
		fs.writeFileSync(file, JSON.stringify({ pid: process.pid, rows: [] }));
		await addDiscovered(cwd, file);
		assert.deepEqual(readFile(file).rows.map((row) => row.key), ["pr-widgets-6"]);
	});
});
