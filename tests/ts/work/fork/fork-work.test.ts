import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { describe, test } from "vitest";
import { forkWork } from "../../../../src/llm_prompts/prompts/pi/extensions/pi-context/work/fork/fork-work.ts";
import { withLockSync } from "../../../../src/llm_prompts/prompts/pi/extensions/pi-context/work/fork/lock.ts";
import { readFile, writeFile, type WorkRow } from "../../../../src/llm_prompts/prompts/pi/extensions/pi-context/work/store.ts";
import { tempDir } from "../../helpers.ts";

const row = (key: string, extra: Partial<WorkRow> = {}): WorkRow => ({ key, text: key, status: "doing", at: 1, ...extra });
const setup = (rows: WorkRow[]) => {
	const file = path.join(tempDir("fork-work"), "s.json");
	writeFile(file, rows);
	return file;
};
const cwd = process.cwd();

describe("a fork managing the ask it staffs", () => {
	test("link and unlink change only its own ask", async () => {
		const file = setup([row("a"), row("b")]);
		await forkWork(file, "a", { action: "link", key: "a", ref: "https://github.com/acme/widgets/pull/5", kind: "pr" }, cwd);
		const rows = readFile(file).rows;
		assert.deepEqual(rows[0].links?.map((link) => link.ref), ["acme/widgets#5"]);
		assert.equal(rows[1].links, undefined);
		await forkWork(file, "a", { action: "unlink", key: "a", ref: "https://github.com/acme/widgets/pull/5", kind: "pr" }, cwd);
		assert.equal(readFile(file).rows[0].links, undefined);
	});

	test("another ask and the lead's actions are refused", async () => {
		const file = setup([row("a"), row("b")]);
		await assert.rejects(forkWork(file, "a", { action: "link", key: "b", ref: "x", kind: "pr" }, cwd), /only its own ask a/);
		for (const action of ["add", "drop", "move", "start", "list"]) await assert.rejects(forkWork(file, "a", { action, key: "a" }, cwd), /link, unlink, wait on pr and done/);
	});

	test("done ends the ask, and is refused while a linked PR is open", async () => {
		const open = { ref: "https://github.com/acme/widgets/pull/5", kind: "pr", events: [] };
		const file = setup([row("a", { links: [open] }), row("b")]);
		await assert.rejects(forkWork(file, "a", { action: "done", key: "a" }, cwd), /wait/);
		await forkWork(file, "b", { action: "done", key: "b" }, cwd);
		assert.equal(readFile(file).rows[1].status, "done");
	});

	test("wait on pr needs linked PRs, then marks the ask waiting on them", async () => {
		const file = setup([row("a")]);
		await assert.rejects(forkWork(file, "a", { action: "wait", key: "a", on: "pr" }, cwd), /linked PRs/);
		await assert.rejects(forkWork(file, "a", { action: "wait", key: "a" }, cwd), /on pr/);
		writeFile(file, [row("a", { links: [{ ref: "https://github.com/acme/widgets/pull/5", kind: "pr", events: [] }] })]);
		await forkWork(file, "a", { action: "wait", key: "a", on: "pr" }, cwd);
		assert.deepEqual([readFile(file).rows[0].status, readFile(file).rows[0].on], ["waiting", "pr"]);
	});

	test("wait on pr from a fork keeps a close-out ask outside the cap", async () => {
		const open = { ref: "https://github.com/acme/widgets/pull/5", kind: "pr", state: "open", events: [] };
		const file = setup([row("a", { closeout: true, links: [open] })]);
		await forkWork(file, "a", { action: "wait", key: "a", on: "pr" }, cwd);
		assert.equal(readFile(file).rows[0].closeout, true);
	});

	test("the lock file is taken while a row changes and removed after", () => {
		const file = setup([row("a")]);
		withLockSync(file, () => assert.ok(fs.existsSync(`${file}.lock`)));
		assert.ok(!fs.existsSync(`${file}.lock`));
	});
});
