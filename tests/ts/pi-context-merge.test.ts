import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { afterAll, describe, test } from "vitest";
import { type Event, type WorktreeProvider, WORKTREE_PROVIDER, land, restoreWorktree, resumeWorktree } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/merge.ts";
import { commit, done, git, newRepo, originRepo, scratch, subjects, writer } from "./merge-helpers.ts";

describe("landing", () => {
	test("a fork that stops without landing loses its worktree only when it left nothing in it, and a resume brings it back", async () => {
		const repo = newRepo();
		const [clean, worked] = [await writer(repo, "clean"), await writer(repo, "worked")];
		commit(worked.path, "worked.txt", "1");
		const blocked: Event = { type: "fork-blocked", reason: "needs input" };
		assert.deepEqual(await land({ tree: clean, first: blocked }), { state: "escalated", reason: "fork is blocked: needs input", removed: true });
		assert.equal((await land({ tree: worked, first: blocked })).removed, false);
		assert.ok(!fs.existsSync(clean.path));
		await restoreWorktree(clean);
		assert.equal(git(clean.path, "symbolic-ref", "--short", "HEAD"), "fork/clean");
	});

	test("a resume whose worktree is gone but whose fork branch is left starts from the current branch when the fork branch holds nothing unmerged", async () => {
		const repo = newRepo();
		const tree = await writer(repo, "stale-branch");
		git(repo, "worktree", "remove", tree.path);
		commit(repo, "moved.txt", "1", "main moved");
		const resumed = await resumeWorktree(tree, path.join(scratch, "worktrees"), "stale-branch");
		assert.equal(git(resumed.path, "rev-parse", "HEAD"), git(repo, "rev-parse", "HEAD"));
	});

	test("a resume whose worktree is gone reuses a fork branch that holds unmerged commits", async () => {
		const repo = newRepo();
		const tree = await writer(repo, "kept-branch");
		commit(tree.path, "k.txt", "1", "kept work");
		git(repo, "worktree", "remove", tree.path);
		commit(repo, "moved.txt", "1", "main moved");
		const resumed = await resumeWorktree(tree, path.join(scratch, "worktrees"), "kept-branch");
		assert.equal(git(resumed.path, "log", "-1", "--format=%s"), "kept work");
	});

	test("a cancelled fork lands nothing and keeps its commits", async () => {
		const repo = newRepo();
		const tree = await writer(repo, "cancelled");
		commit(tree.path, "a.txt", "1", "work");
		const before = git(repo, "rev-parse", "HEAD");
		const landing = await land({ tree, first: done, signal: AbortSignal.abort() });
		assert.deepEqual([landing.state, landing.reason, landing.removed], ["escalated", "cancelled before landing", false]);
		assert.equal(git(repo, "rev-parse", "HEAD"), before);
		assert.ok(fs.existsSync(tree.path));
	});

	test("with rebase, parallel writers on one base each land after rebasing onto the branch the others advanced, and a conflicting one is left as it was", async () => {
		const repo = newRepo();
		const [first, second, clash] = [await writer(repo, "first"), await writer(repo, "second"), await writer(repo, "clash")];
		commit(first.path, "a.txt", "1", "first work");
		commit(second.path, "b.txt", "2", "second work");
		commit(clash.path, "a.txt", "3", "clash work");
		const landings = await Promise.all([first, second, clash].map((tree) => land({ tree, first: done, rebase: true })));
		assert.deepEqual(landings.map((landing) => landing.state), ["landed", "landed", "escalated"]);
		assert.deepEqual(subjects(repo, "HEAD~2..HEAD"), ["second work", "first work"]);
		assert.match(landings[2].reason ?? "", /rebasing onto main conflicts in a\.txt/);
		assert.equal(git(clash.path, "status", "--porcelain"), "");
		assert.deepEqual(subjects(clash.path, "HEAD~1..HEAD"), ["clash work"]);
		const loose = await writer(repo, "loose");
		commit(loose.path, "c.txt", "4", "loose work");
		commit(repo, "d.txt", "5", "lead moved");
		assert.match((await land({ tree: loose, first: done })).reason ?? "", /do not sit on the current main/);
	});

	test("with rebase, a writer with two commits the lead squashed into main and pushed and one new commit keeps all three and names the two", async () => {
		const repo = originRepo("partial");
		const tree = await writer(repo, "partial");
		commit(tree.path, "a.txt", "1", "work a");
		const a = git(tree.path, "rev-parse", "HEAD");
		commit(tree.path, "b.txt", "2", "work b");
		const b = git(tree.path, "rev-parse", "HEAD");
		commit(tree.path, "d.txt", "4", "work d");
		const own = git(tree.path, "rev-parse", "HEAD");
		for (const [file, text] of [["a.txt", "1"], ["b.txt", "2"], ["c.txt", "3"]]) fs.writeFileSync(path.join(repo, file), text);
		git(repo, "add", "a.txt", "b.txt", "c.txt");
		git(repo, "commit", "-m", "lead landed a, b and c");
		git(repo, "push", "-q", "origin", "main");
		const landing = await land({ tree, first: done, rebase: true });
		assert.equal(landing.state, "escalated");
		assert.ok((landing.reason ?? "").includes(`dropped 2 of 3 commits (${a.slice(0, 7)} work a; ${b.slice(0, 7)} work b)`), landing.reason);
		assert.ok(!(landing.reason ?? "").includes("work d"), landing.reason);
		assert.equal(git(tree.path, "rev-parse", tree.branch), own);
		assert.equal(git(tree.path, "rev-parse", "HEAD"), own);
		assert.equal(landing.removed, false);
		assert.ok(fs.existsSync(tree.path));
	});

	test("with rebase, a writer started from a commit the lead then amended is not replayed over the amend", async () => {
		const repo = newRepo();
		commit(repo, "x.txt", "1", "lead x");
		const tree = await writer(repo, "stale");
		commit(tree.path, "a.txt", "1", "stale work");
		git(repo, "rm", "-q", "x.txt");
		git(repo, "commit", "-q", "--amend", "--allow-empty", "-m", "lead without x");
		const landing = await land({ tree, first: done, rebase: true });
		assert.equal(landing.state, "escalated");
		assert.match(landing.reason ?? "", /do not sit on the current main/);
		assert.equal(fs.existsSync(path.join(repo, "x.txt")), false);
		assert.deepEqual(subjects(tree.path, "HEAD~1..HEAD"), ["stale work"]);
	});

	test("rewritten commits on the current base fast-forward the main checkout", async () => {
		const repo = newRepo();
		const tree = await writer(repo, "rewrite");
		commit(tree.path, "a.txt", "1", "first");
		commit(tree.path, "a.txt", "2", "second");
		git(tree.path, "reset", "--soft", "HEAD~2");
		git(tree.path, "commit", "-m", "squashed");
		const landing = await land({ tree, first: done });
		assert.equal(landing.state, "landed");
		assert.equal(landing.sha, git(repo, "rev-parse", "HEAD"));
		assert.deepEqual(subjects(repo, "HEAD~1..HEAD"), ["squashed"]);
		assert.ok(!fs.existsSync(tree.path));
	});

	test("a fork that rebased the base's commits onto a newer origin/main lands on its tip", async () => {
		const repo = newRepo();
		git(repo, "update-ref", "refs/remotes/origin/main", "HEAD");
		commit(repo, "lead.txt", "1", "lead");
		const tree = await writer(repo, "rebased");
		git(tree.path, "reset", "-q", "--hard", "origin/main");
		commit(tree.path, "up.txt", "1", "upstream");
		git(tree.path, "update-ref", "refs/remotes/origin/main", "HEAD");
		git(tree.path, "cherry-pick", "main");
		commit(tree.path, "a.txt", "1", "fork work");
		const landing = await land({ tree, first: done });
		assert.deepEqual([landing.state, landing.reason], ["landed", undefined]);
		assert.deepEqual(subjects(repo, "HEAD~3..HEAD"), ["fork work", "lead", "upstream"]);
		assert.equal(git(repo, "status", "--porcelain"), "");
	});

	test("a fork that folded a fixup into a commit of a PR branch behind origin/main lands on that branch", async () => {
		const repo = newRepo();
		git(repo, "update-ref", "refs/remotes/origin/main", "HEAD");
		const pr = path.join(scratch, "pr-worktree");
		git(repo, "worktree", "add", "-q", "-b", "feat/pr", pr);
		commit(pr, "pr.txt", "1", "pr work");
		commit(repo, "up.txt", "1", "upstream");
		git(repo, "update-ref", "refs/remotes/origin/main", "HEAD");
		const tree = await writer(pr, "fold-pr");
		commit(tree.path, "pr.txt", "2", "fixup! pr work");
		execFileSync("git", ["rebase", "-q", "-i", "--autosquash", "HEAD~2"], { cwd: tree.path, env: { ...process.env, GIT_SEQUENCE_EDITOR: "true" } });
		const landing = await land({ tree, first: done });
		assert.deepEqual([landing.state, landing.reason], ["landed", undefined]);
		assert.equal(git(pr, "symbolic-ref", "--short", "HEAD"), "feat/pr");
		assert.deepEqual(subjects(pr, "origin/main..HEAD"), ["pr work"]);
		assert.equal(git(pr, "show", "HEAD:pr.txt"), "2");
	});

	test("a fork that rebased away a merge commit of a PR branch escalates", async () => {
		const repo = newRepo();
		git(repo, "update-ref", "refs/remotes/origin/main", "HEAD");
		const pr = path.join(scratch, "pr-merged");
		git(repo, "worktree", "add", "-q", "-b", "feat/merged", pr);
		commit(pr, "pr.txt", "1", "pr work");
		commit(repo, "up.txt", "1", "upstream");
		git(repo, "update-ref", "refs/remotes/origin/main", "HEAD");
		git(pr, "merge", "-q", "--no-ff", "-m", "merge main", "origin/main");
		const tree = await writer(pr, "flatten");
		commit(tree.path, "pr.txt", "2", "fixup! pr work");
		execFileSync("git", ["rebase", "-q", "-i", "--autosquash", "origin/main"], { cwd: tree.path, env: { ...process.env, GIT_SEQUENCE_EDITOR: "true" } });
		assert.match((await land({ tree, first: done })).reason ?? "", /do not sit on the current feat\/merged/);
	});

	test("a fork on a newer origin/main that dropped a base commit escalates", async () => {
		const repo = newRepo();
		git(repo, "update-ref", "refs/remotes/origin/main", "HEAD");
		commit(repo, "lead.txt", "1", "lead");
		const tree = await writer(repo, "dropped");
		git(tree.path, "reset", "-q", "--hard", "origin/main");
		commit(tree.path, "up.txt", "1", "upstream");
		git(tree.path, "update-ref", "refs/remotes/origin/main", "HEAD");
		commit(tree.path, "a.txt", "1", "fork work");
		assert.match((await land({ tree, first: done })).reason ?? "", /do not sit on the current main/);
	});

	test("a fork on a newer origin/main that folded a fixup into a base commit lands, but another commit with its subject does not stand in for it", async () => {
		for (const [name, file, landed] of [["folded", "lead.txt", true], ["impostor", "other.txt", false]] as const) {
			const repo = newRepo();
			git(repo, "update-ref", "refs/remotes/origin/main", "HEAD");
			commit(repo, "lead.txt", "1", "lead");
			const tree = await writer(repo, name);
			git(tree.path, "reset", "-q", "--hard", "origin/main");
			commit(tree.path, "up.txt", "1", "upstream");
			git(tree.path, "update-ref", "refs/remotes/origin/main", "HEAD");
			commit(tree.path, file, "2", "lead");
			const landing = await land({ tree, first: done });
			assert.equal(landing.state === "landed", landed, `${name}: ${landing.reason}`);
		}
	});

	test("a fork with no commits lands as a no-op and drops its worktree", async () => {
		const repo = newRepo();
		const tree = await writer(repo, "empty");
		assert.deepEqual(await land({ tree, first: done }), { state: "landed", note: undefined });
		assert.ok(!fs.existsSync(tree.path));
	});

	test("a branchless writer on a branch that tracks an origin branch escalates, keeps its commits and says to give it a branch", async () => {
		const repo = originRepo("tracked");
		git(repo, "branch", "--set-upstream-to=origin/main", "main");
		const before = git(repo, "rev-parse", "HEAD");
		const tree = await writer(repo, "tracked");
		commit(tree.path, "a.txt", "1", "fork work");
		const landing = await land({ tree, first: done });
		assert.equal(landing.state, "escalated");
		assert.match(landing.reason ?? "", /main tracks origin\/main.*give the fork a branch/is);
		assert.equal(git(repo, "rev-parse", "HEAD"), before);
		assert.ok(fs.existsSync(tree.path));
		assert.deepEqual(subjects(tree.path, "main..HEAD"), ["fork work"]);
	});

	test("commits that cannot land escalate and keep the worktree", async () => {
		const cases: [string, (tree: Awaited<ReturnType<typeof writer>>, repo: string) => void, RegExp][] = [
			["dirty", (tree) => fs.writeFileSync(path.join(tree.path, "loose.txt"), "x"), /uncommitted changes/],
			["fixup", (tree) => commit(tree.path, "a.txt", "1", "fixup! edit shared.txt"), /fixup!/],
			["private", (tree) => commit(tree.path, "a.txt", "token secret-42"), /private/],
			["home", (tree) => commit(tree.path, "a.txt", `${os.homedir()}/notes`), /private/],
			["off-branch", (tree) => (commit(tree.path, "a.txt", "1"), git(tree.path, "switch", "-q", "--detach")), /left fork\/off-branch/],
			["stale base", (tree, repo) => (commit(tree.path, "a.txt", "1"), commit(repo, "b.txt", "main moved")), /do not sit on the current main/],
			["main dirty", (tree, repo) => (commit(tree.path, "a.txt", "1"), fs.writeFileSync(path.join(repo, "loose.txt"), "x")), /main checkout changed/],
		];
		for (const [name, setup, reason] of cases) {
			const repo = newRepo();
			const tree = await writer(repo, name.replace(" ", "-"));
			setup(tree, repo);
			const landing = await land({ tree, first: done, privateNames: "secret-[0-9]+" });
			assert.equal(landing.state, "escalated", name);
			assert.match(landing.reason ?? "", reason, name);
			assert.ok(fs.existsSync(tree.path), name);
		}
	});

	test("a fork that changes a file left uncommitted in the main checkout escalates with git's reason, not a moved base", async () => {
		const repo = newRepo();
		commit(repo, "shared.txt", "base", "add shared.txt");
		fs.writeFileSync(path.join(repo, "shared.txt"), "local edit");
		const tree = await writer(repo, "overlap");
		commit(tree.path, "shared.txt", "fork edit");
		const landing = await land({ tree, first: done });
		assert.equal(landing.state, "escalated");
		assert.match(landing.reason ?? "", /uncommitted changes in the main checkout block landing fork\/overlap: .*shared\.txt/s);
		assert.doesNotMatch(landing.reason ?? "", /moved during the fork/);
	});

	test("a failed fork escalates", async () => {
		const repo = newRepo();
		const tree = await writer(repo, "failed");
		assert.equal((await land({ tree, first: { type: "fork-failed", reason: "boom" } })).reason, "fork failed: boom");
	});

	test("a writer forked from a team's worktree gets its own branch when another fork of the same name kept fork/<name>", async () => {
		const repo = newRepo();
		const kept = await writer(repo, "member");
		const team = await writer(repo, "team");
		const member = await writer(team.path, "member");
		assert.notEqual(member.branch, kept.branch);
		assert.equal(git(member.path, "symbolic-ref", "--short", "HEAD"), member.branch);
		assert.equal(git(kept.path, "symbolic-ref", "--short", "HEAD"), kept.branch);
		const again = await writer(repo, "member");
		assert.equal(new Set([kept.path, member.path, again.path, kept.branch, member.branch, again.branch]).size, 6);
	});

	test("writers forked together from one repository run their git worktree commands one at a time", async () => {
		const repo = newRepo();
		const bin = fs.mkdtempSync(path.join(scratch, "bin-"));
		const log = path.join(bin, "log");
		const real = execFileSync("sh", ["-c", "command -v git"], { encoding: "utf8" }).trim();
		fs.writeFileSync(path.join(bin, "git"), `#!/bin/sh\n[ "$1" = worktree ] || exec ${real} "$@"\necho start >> ${log}\nsleep 0.2\n${real} "$@"\ncode=$?\necho end >> ${log}\nexit $code\n`, { mode: 0o755 });
		const saved = process.env.PATH;
		process.env.PATH = `${bin}${path.delimiter}${saved}`;
		try {
			await Promise.all(["together-1", "together-2"].map((name) => writer(repo, name)));
		} finally {
			process.env.PATH = saved;
		}
		assert.doesNotMatch(fs.readFileSync(log, "utf8"), /start\nstart/);
	});

	for (const [label, work, reused] of [
		["holds nothing unmerged is deleted and its name reused", false, true],
		["holds unmerged commits is kept", true, false],
	] as const) {
		test(`a left fork/<name> branch with no worktree that ${label}`, async () => {
			const repo = newRepo();
			const left = await writer(repo, "left");
			if (work) commit(left.path, "left.txt", "1");
			git(repo, "worktree", "remove", left.path);
			const tip = git(repo, "rev-parse", "fork/left");
			const next = await writer(repo, "left");
			assert.equal(next.branch, reused ? "fork/left" : "fork/left-2");
			if (!reused) assert.equal(git(repo, "rev-parse", "fork/left"), tip);
		});
	}

	test("a writer leaves out the contribute copies on main and lands its work on main above them", async () => {
		const repo = originRepo("copied");
		commit(repo, "copy.txt", "1", "feat: copy\n\nContribute-Copy: 0123abc");
		commit(repo, "after.txt", "1", "local after");
		const [tree, idle] = [await writer(repo, "after-copy"), await writer(repo, "idle")];
		assert.equal((await land({ tree: idle, first: { type: "fork-blocked", reason: "idle" } })).removed, true);
		assert.deepEqual(subjects(tree.path, "origin/main..HEAD"), ["local after", "local only"]);
		commit(tree.path, "work.txt", "1", "writer work");
		assert.equal((await land({ tree, first: done })).state, "landed");
		assert.deepEqual(subjects(repo, "origin/main..main"), ["writer work", "local after", "feat: copy", "local only"]);
	});

	test("a writer leaves out a copy on main that has no trailer when the contribute record holds its author time and subject", async () => {
		const repo = originRepo("recorded");
		commit(repo, "copy.txt", "1", "feat: old copy");
		const record = path.join(scratch, "recorded-worktrees.json");
		const copied = git(repo, "log", "-1", "--format=%at%x09%s");
		fs.writeFileSync(record, JSON.stringify({ entries: [{ repo: fs.realpathSync(repo), branch: "feat/old", copied }, { repo: "/elsewhere", branch: "feat/other", copied: "1\tlocal only" }] }));
		process.env.LLM_PROMPTS_CONTRIBUTE_RECORD = record;
		try {
			const tree = await writer(repo, "recorded");
			assert.deepEqual(subjects(tree.path, "origin/main..HEAD"), ["local only"]);
		} finally {
			delete process.env.LLM_PROMPTS_CONTRIBUTE_RECORD;
		}
	});

	test("a writer reads the contribute record under LLM_PROMPTS_HOME with a leading ~ expanded to the home folder", async () => {
		const repo = originRepo("tilde");
		commit(repo, "copy.txt", "1", "feat: old copy");
		const home = fs.mkdtempSync(path.join(scratch, "home-"));
		const data = path.join(home, "prompts-home", "llm-prompts", "data");
		fs.mkdirSync(data, { recursive: true });
		const copied = git(repo, "log", "-1", "--format=%at%x09%s");
		fs.writeFileSync(path.join(data, "contribute-worktrees.json"), JSON.stringify({ entries: [{ repo: fs.realpathSync(repo), branch: "feat/old", copied }] }));
		const saved = { HOME: process.env.HOME, LLM_PROMPTS_HOME: process.env.LLM_PROMPTS_HOME };
		Object.assign(process.env, { HOME: home, LLM_PROMPTS_HOME: "~/prompts-home" });
		try {
			const tree = await writer(repo, "tilde");
			assert.deepEqual(subjects(tree.path, "origin/main..HEAD"), ["local only"]);
		} finally {
			for (const [key, value] of Object.entries(saved)) {
				if (value === undefined) delete process.env[key];
				else process.env[key] = value;
			}
		}
	});

	test("a writer that left out the copies and cannot rebase onto main above them is refused, and main keeps the copies", async () => {
		const repo = originRepo("copy-subject");
		commit(repo, "copy.txt", "1", "feat: copy\n\nContribute-Copy: 0123abc");
		const tree = await writer(repo, "same-subject");
		commit(tree.path, "copy.txt", "2", "feat: copy");
		const landed = await land({ tree, first: done });
		assert.equal(landed.state, "escalated");
		assert.match(landed.reason ?? "", /rebasing onto main conflicts in copy\.txt/);
		assert.deepEqual(subjects(repo, "origin/main..main"), ["feat: copy", "local only"]);
	});

	test("a writer on a linked worktree that rewrites a commit the base holds keeps its branch", async () => {
		const repo = originRepo("linked-reword");
		commit(repo, "copy.txt", "1", "feat: copy\n\nContribute-Copy: 0123abc");
		const linked = path.join(scratch, "linked-reword");
		git(repo, "worktree", "add", "-q", "-b", "fix/x", linked);
		commit(linked, "fix.txt", "1", "fix: x");
		const tree = await writer(linked, "reword");
		git(tree.path, "commit", "-q", "--amend", "-m", "fix: x reworded");
		const rewritten = git(tree.path, "rev-parse", "HEAD");
		const landed = await land({ tree, first: done });
		assert.equal(landed.state, "escalated");
		assert.match(landed.reason ?? "", new RegExp(`dropped 1 of 1 commits \\(${rewritten.slice(0, 7)} fix: x reworded\\), as fix/x already holds their changes; check whether they already landed`));
		assert.equal(git(tree.path, "rev-parse", tree.branch), rewritten);
		assert.equal(landed.removed, false);
		assert.ok(fs.existsSync(tree.path));
	});

	test("a writer starts from main with its copies, and says why, when main holds a merge commit", async () => {
		const repo = originRepo("copy-merge");
		git(repo, "switch", "-q", "-c", "side");
		commit(repo, "side.txt", "1", "side");
		git(repo, "switch", "-q", "main");
		git(repo, "merge", "-q", "--no-ff", "-m", "merge side", "side");
		commit(repo, "copy.txt", "1", "feat: copy\n\nContribute-Copy: 0123abc");
		const tree = await writer(repo, "held");
		assert.match(tree.held ?? "", /merge commit/);
		assert.equal(tree.replayed, undefined);
		assert.equal(git(tree.path, "rev-parse", "HEAD"), git(repo, "rev-parse", "main"));
	});
});

describe("worktree provider", () => {
	const registered = globalThis as { [WORKTREE_PROVIDER]?: WorktreeProvider };
	afterAll(() => delete registered[WORKTREE_PROVIDER]);
	const removed: string[] = [];
	/** Clones the target into a git checkout nested in a bigger directory, or declines a target named in `declined`. */
	const clones = (declined = ""): WorktreeProvider => ({
		create: async (target, branch, base) => {
			if (target === declined) return undefined;
			const dir = path.join(scratch, "provided", path.basename(target));
			git(scratch, "clone", "-q", "-b", base, target, path.join(dir, "src", "checkout"));
			git(path.join(dir, "src", "checkout"), "switch", "-q", "-c", branch);
			return { path: dir, gitDir: path.join(dir, "src", "checkout") };
		},
		remove: async (dir) => void (removed.push(dir), fs.rmSync(dir, { recursive: true })),
	});

	test("makes the worktree, lands its commits from the nested checkout and removes it", async () => {
		const repo = newRepo();
		registered[WORKTREE_PROVIDER] = clones();
		const tree = await writer(repo, "provided");
		assert.equal(tree.path, path.join(scratch, "provided", path.basename(repo)));
		commit(tree.checkout!, "a.txt", "1", "from the provider");
		const landing = await land({ tree, first: done });
		assert.equal(landing.state, "landed");
		assert.deepEqual(subjects(repo, "HEAD~1..HEAD"), ["from the provider"]);
		assert.deepEqual(removed, [tree.path]);
		assert.ok(!fs.existsSync(tree.path));
	});

	test("a declined target gets a git worktree", async () => {
		const repo = newRepo();
		registered[WORKTREE_PROVIDER] = clones(repo);
		const tree = await writer(repo, "declined");
		assert.equal(tree.provided, undefined);
		assert.equal(git(tree.path, "symbolic-ref", "--short", "HEAD"), "fork/declined");
	});
});
