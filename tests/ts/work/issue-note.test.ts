import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { describe, onTestFinished, test } from "vitest";
import { tempDir, useEnv } from "../helpers.ts";
import { fakeRunner } from "./fakes/runner.ts";
import { load, storedFile } from "./helpers.ts";

const NOTE = /has no linked issue, but its work is in acme\/tool, which tracks work with issues\. File or find one, then `work link a acme\/tool#<n> issue`/;

async function setup(remote = "git@github.com:acme/tool.git") {
	const loaded = await load();
	const forks = path.join(loaded.agentDir, "pi-context", "forks.json");
	fs.writeFileSync(forks, JSON.stringify({ maxWork: 2, ownRepos: ["github.com/acme/tool"] }));
	execFileSync("git", ["init", "-q"], { cwd: loaded.cwd });
	execFileSync("git", ["remote", "add", "origin", remote], { cwd: loaded.cwd });
	const result = async (toolName: string, input: object) => {
		const out = (await loaded.ext.fire("tool_call", { toolName, input }, loaded.ctx)) as { reason?: string } | undefined;
		return out?.reason ?? "ok";
	};
	/** Sets the links of ask `key` in the stored work file, as `work link` would. */
	const link = (key: string, links: object[]) => {
		const file = storedFile(loaded.agentDir, "s1");
		const stored = JSON.parse(fs.readFileSync(file, "utf8"));
		stored.rows.find((row: { key: string }) => row.key === key).links = links;
		fs.writeFileSync(file, JSON.stringify(stored));
	};
	/** Adds an ask the way an older session left it: with the repo untracked, so `work add` accepts it without an issue. */
	const work = async (input: { action: string; key?: string; text?: string; type?: string; ref?: string }) => {
		if (input.action !== "add" || input.ref) return loaded.work(input);
		fs.writeFileSync(forks, JSON.stringify({ maxWork: 2 }));
		try {
			return await loaded.work(input);
		} finally {
			fs.writeFileSync(forks, JSON.stringify({ maxWork: 2, ownRepos: ["github.com/acme/tool"] }));
		}
	};
	return { ...loaded, work, strictWork: loaded.work, result, link };
}

describe("work issue note", () => {
	useEnv({ PI_CONTEXT_CHILD: undefined });

	test("fork, fork_resume and work start on an ask in a tracked repo with no issue name the link fix", async () => {
		const { work, result } = await setup();
		await work({ action: "add", key: "a", text: "fix a" });
		assert.match(await result("fork", { name: "f", task: "t", work: "a" }), NOTE);
		assert.match(await result("fork_resume", { name: "f", task: "t", work: "a" }), NOTE);
		assert.match(await result("work", { action: "start", key: "a" }), NOTE);
	});

	test("a linked PR names the ask's repo over the cwd remote", async () => {
		const { work, result, link } = await setup("git@github.com:other/thing.git");
		await work({ action: "add", key: "a", text: "fix a" });
		assert.equal(await result("fork", { name: "f", task: "t", work: "a" }), "ok");
		link("a", [{ ref: "acme/tool#5", kind: "pr" }]);
		assert.match(await result("fork", { name: "f", task: "t", work: "a" }), NOTE);
	});

	test("the cwd remote matches github.com exactly, in scp, ssh and https forms, read on each call", async () => {
		const { work, result, cwd } = await setup("ssh://git@github.com:22/acme/tool.git");
		await work({ action: "add", key: "a", text: "fix a" });
		assert.match(await result("fork", { name: "f", task: "t", work: "a" }), NOTE);
		execFileSync("git", ["remote", "set-url", "origin", "https://notgithub.com/acme/tool.git"], { cwd });
		assert.equal(await result("fork", { name: "f", task: "t", work: "a" }), "ok");
		execFileSync("git", ["remote", "set-url", "origin", "https://git.example.org/github.com/acme/tool.git"], { cwd });
		assert.equal(await result("fork", { name: "f", task: "t", work: "a" }), "ok");
		execFileSync("git", ["remote", "set-url", "origin", "https://github.com/acme/tool"], { cwd });
		assert.match(await result("fork", { name: "f", task: "t", work: "a" }), NOTE);
	});

	test("work add resolves the issue-ref repo from target, and its refusal names target", async () => {
		const { strictWork } = await setup();
		const target = fs.mkdtempSync(path.join(os.tmpdir(), "target-"));
		execFileSync("git", ["init", "-q"], { cwd: target });
		execFileSync("git", ["remote", "add", "origin", "git@github.com:acme/private.git"], { cwd: target });
		await strictWork({ action: "add", key: "a", text: "fix a", type: "fix", target });
		await assert.rejects(strictWork({ action: "add", key: "b", text: "fix b", type: "feature" }), /pass `target` as the repo checkout/);
	});

	test("a fork with a target checkout uses the target's origin, not the cwd's", async () => {
		const { work, result } = await setup();
		const target = fs.mkdtempSync(path.join(os.tmpdir(), "target-"));
		execFileSync("git", ["init", "-q"], { cwd: target });
		execFileSync("git", ["remote", "add", "origin", "git@github.com:acme/private.git"], { cwd: target });
		await work({ action: "add", key: "a", text: "fix a" });
		assert.equal(await result("fork", { name: "f", task: "t", work: "a", target }), "ok");
		execFileSync("git", ["remote", "set-url", "origin", "git@github.com:acme/tool.git"], { cwd: target });
		assert.match(await result("fork", { name: "f", task: "t", work: "a", target }), NOTE);
	});

	test("a work start of an unlinked ask is refused even when the cap would leave it queued", async () => {
		const { work, result } = await setup();
		for (const key of ["a", "b", "c"]) await work({ action: "add", key, text: `fix ${key}` });
		assert.match(await result("work", { action: "start", key: "c" }), /work link c acme\/tool#<n> issue/);
	});

	test("an ask with a linked issue, an untracked repo or no work key gets no note", async () => {
		const { work, result, link, agentDir } = await setup();
		await work({ action: "add", key: "a", text: "fix a" });
		assert.equal(await result("fork", { name: "f", task: "t" }), "ok");
		assert.equal(await result("work", { action: "link", key: "a" }), "ok");
		fs.writeFileSync(path.join(agentDir, "pi-context", "forks.json"), JSON.stringify({ maxWork: 2 }));
		assert.equal(await result("fork", { name: "f", task: "t", work: "a" }), "ok");
		fs.writeFileSync(path.join(agentDir, "pi-context", "forks.json"), JSON.stringify({ maxWork: 2, ownRepos: ["github.com/acme/tool"] }));
		link("a", [{ ref: "acme/tool#7", kind: "issue" }]);
		assert.equal(await result("fork", { name: "f", task: "t", work: "a" }), "ok");
	});

	test("work add without a ref in a tracked repo is refused with the link fix and adds no ask", async () => {
		const { strictWork, ext, ctx } = await setup();
		await assert.rejects(strictWork({ action: "add", key: "a", text: "fix a" }), /a has no linked issue, but its work is in acme\/tool[^]*`work link a acme\/tool#<n> issue`[^]*Or add it with ref <owner\/repo>#<n> and kind issue/);
		assert.doesNotMatch(ext.module.workNote(ctx), /\ba\b/);
	});

	test("the work note lists the asks until an issue is linked", async () => {
		const { work, ext, ctx, link } = await setup();
		for (const key of ["a", "b", "c"]) await work({ action: "add", key, text: `fix ${key}` });
		assert.match(ext.module.workNote(ctx), /\| no issue: a, b, c\]$/);
		link("a", [{ ref: "acme/tool#7", kind: "issue" }]);
		assert.match(ext.module.workNote(ctx), /\| no issue: b, c\]$/);
	});

	test("work add in an untracked repo gets no note", async () => {
		const { strictWork: work, ext, ctx, agentDir } = await setup();
		fs.writeFileSync(path.join(agentDir, "pi-context", "forks.json"), JSON.stringify({ maxWork: 2 }));
		assert.doesNotMatch(await work({ action: "add", key: "a", text: "fix a" }), NOTE);
		assert.doesNotMatch(ext.module.workNote(ctx), /no issue/);
	});
});

describe("work add without an issue", () => {
	useEnv({ PI_CONTEXT_CHILD: undefined });

	test("a research, chore or fix ask adds with no issue, but a feature ask is refused", async () => {
		const loaded = await setup();
		await assert.rejects(loaded.strictWork({ action: "add", key: "retro", text: "retro" }), /sweep or retrospective, adds with type research or chore/);
		await assert.rejects(loaded.strictWork({ action: "add", key: "feat", text: "add it", type: "feature" }), /a small fix adds with type fix/);
		assert.match(await loaded.strictWork({ action: "add", key: "retro", text: "retro", type: "research" }), /started retro/);
		assert.match(await loaded.strictWork({ action: "add", key: "sweep", text: "sweep", type: "chore" }), /started sweep/);
		assert.match(await loaded.strictWork({ action: "add", key: "fixit", text: "fix it", type: "fix" }), /queued fixit/);
		await loaded.strictWork({ action: "add", key: "fixpr", text: "fix it", type: "fix" });
		loaded.link("fixpr", [{ ref: "acme/tool#5", kind: "pr" }]);
		for (const [toolName, input] of [["fork", { name: "f", task: "t", work: "fixpr" }], ["work", { action: "start", key: "fixpr" }]] as const) {
			assert.equal(await loaded.ext.fire("tool_call", { toolName, input }, loaded.ctx), undefined);
		}
	});

	test("a review ask takes a PR link in place of an issue, and the error for it says so", async () => {
		const loaded = await setup();
		await assert.rejects(loaded.strictWork({ action: "add", key: "rev", text: "review it", type: "review" }), /type review adds with a PR as ref/);
		await assert.rejects(loaded.strictWork({ action: "add", key: "feat", text: "add it", type: "feature" }), (error: Error) => !/type review/.test(error.message));
		await loaded.work({ action: "add", key: "rev", text: "review it", type: "review" });
		loaded.link("rev", [{ ref: "acme/tool#5", kind: "pr" }]);
		for (const [toolName, input] of [["fork", { name: "f", task: "t", work: "rev" }], ["work", { action: "start", key: "rev" }]] as const) {
			assert.equal(await loaded.ext.fire("tool_call", { toolName, input }, loaded.ctx), undefined);
		}
		await assert.rejects(loaded.strictWork({ action: "add", key: "feat2", text: "add it", type: "feature", ref: "acme/tool#5", kind: "pr" }), /has no linked issue/);
	});

	test("work add with a PR ref also links the one issue the PR closes, and none where it closes no or several", async () => {
		const loaded = await setup();
		const dir = tempDir("closing");
		const fake = fakeRunner(dir);
		fake.install();
		onTestFinished(fake.restore);
		const closing = (n: number, ...issues: number[]) => fs.writeFileSync(path.join(dir, `closing-${n}`), issues.map((issue) => `https://github.com/acme/tool/issues/${issue}\n`).join(""));
		closing(5, 7);
		await loaded.strictWork({ action: "add", key: "one", text: "fix", type: "fix", ref: "acme/tool#5", kind: "pr" });
		const links = () => JSON.parse(fs.readFileSync(storedFile(loaded.agentDir, "s1"), "utf8")).rows.find((row: { key: string }) => row.key === "one").links;
		assert.deepEqual(links().map((l: { ref: string; kind: string }) => `${l.kind} ${l.ref}`), ["pr acme/tool#5", "issue acme/tool#7"]);
		closing(6, 7, 8);
		await assert.rejects(loaded.strictWork({ action: "add", key: "many", text: "add it", type: "feature", ref: "acme/tool#6", kind: "pr" }), /has no linked issue/);
		closing(9);
		await assert.rejects(loaded.strictWork({ action: "add", key: "none", text: "add it", type: "feature", ref: "acme/tool#9", kind: "pr" }), /has no linked issue/);
	});

	test("a research ask passes the work start and fork gate and is left out of the work note", async () => {
		const loaded = await setup();
		await loaded.strictWork({ action: "add", key: "retro", text: "retro", type: "research" });
		for (const [toolName, input] of [["fork", { name: "f", task: "t", work: "retro" }], ["work", { action: "start", key: "retro" }]] as const) {
			assert.equal(await loaded.ext.fire("tool_call", { toolName, input }, loaded.ctx), undefined);
		}
		assert.doesNotMatch(loaded.ext.module.workNote(loaded.ctx), /no issue/);
	});
});

describe("work issue gate", () => {
	useEnv({ PI_CONTEXT_CHILD: undefined });

	const call = async (loaded: Awaited<ReturnType<typeof setup>>, toolName: string, input: object) =>
		(await loaded.ext.fire("tool_call", { toolName, input }, loaded.ctx)) as { block?: boolean; reason?: string } | undefined;

	test("fork, fork_resume and work start refuse an unlinked ask in a tracked repo, until work link", async () => {
		const loaded = await setup();
		await loaded.work({ action: "add", key: "a", text: "fix a" });
		for (const [toolName, input] of [["fork", { name: "f", task: "t", work: "a" }], ["fork_resume", { name: "f", task: "t", work: "a" }], ["work", { action: "start", key: "a" }]] as const) {
			const out = await call(loaded, toolName, input);
			assert.equal(out?.block, true);
			assert.match(out?.reason ?? "", /work link a acme\/tool#<n> issue/);
		}
		loaded.link("a", [{ ref: "acme/tool#5", kind: "issue" }]);
		assert.equal(await call(loaded, "fork", { name: "f", task: "t", work: "a" }), undefined);
	});

	test("an ask whose work is outside a tracked repo proceeds", async () => {
		const loaded = await setup();
		const target = fs.mkdtempSync(path.join(os.tmpdir(), "target-"));
		await loaded.work({ action: "add", key: "a", text: "fix a" });
		assert.equal(await call(loaded, "fork", { name: "f", task: "t", work: "a", target }), undefined);
	});

	test("work add takes a non-GitHub ref as the tracker item, and still refuses no ref", async () => {
		const { strictWork } = await setup();
		await assert.rejects(strictWork({ action: "add", key: "a", text: "fix a", type: "feature" }), NOTE);
		await strictWork({ action: "add", key: "b", text: "fix b", type: "feature", ref: "REV-12345" });
	});

	test("work add target takes the repo from that directory, not the session cwd", async () => {
		const { strictWork, result } = await setup();
		const other = fs.mkdtempSync(path.join(os.tmpdir(), "target-"));
		execFileSync("git", ["init", "-q"], { cwd: other });
		execFileSync("git", ["remote", "add", "origin", "git@internal.example:team/thing.git"], { cwd: other });
		await strictWork({ action: "add", key: "c", text: "fix c", type: "feature", target: other });
		assert.equal(await result("work", { action: "start", key: "c" }), "ok");
	});
});
