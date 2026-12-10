import { execFileSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { after } from "node:test";
import { type Event, createWorktree } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/merge.ts";

export const scratch = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), "pi-context-merge-")));
after(() => fs.rmSync(scratch, { recursive: true }));

export const git = (cwd: string, ...args: string[]) => execFileSync("git", ["-c", "user.name=t", "-c", "user.email=t@example.com", ...args], { cwd, encoding: "utf8", stdio: "pipe" }).trim();
let repoCount = 0;

export function newRepo() {
	const repo = path.join(scratch, `repo${repoCount++}`);
	fs.mkdirSync(repo);
	git(repo, "init", "-b", "main");
	git(repo, "config", "user.email", "t@example.com");
	git(repo, "config", "user.name", "t");
	commit(repo, "shared.txt", "one\ntwo\nthree\n");
	return fs.realpathSync(repo);
}

export function commit(dir: string, file: string, text: string, message = `edit ${file}`) {
	fs.writeFileSync(path.join(dir, file), text);
	git(dir, "add", file);
	git(dir, "commit", "-m", message);
}

export const subjects = (dir: string, range: string) => git(dir, "log", "--format=%s", range).split("\n").filter(Boolean);

export const writer = (repo: string, name: string) => createWorktree(repo, path.join(scratch, "worktrees"), name);
export const done: Event = { type: "fork-done" };

/** A repo with an origin remote at main and one local-only commit. */
export function originRepo(name: string) {
	const repo = newRepo();
	const remote = path.join(scratch, `${name}.git`);
	git(scratch, "init", "-q", "--bare", remote);
	git(repo, "remote", "add", "origin", remote);
	git(repo, "push", "-q", "origin", "main");
	git(repo, "fetch", "-q", "origin");
	commit(repo, "local.txt", "1", "local only");
	return repo;
}
export const own = (repo: string, name: string) => createWorktree(repo, path.join(scratch, "worktrees"), name, { base: "origin/main", branch: "feature/own" });

/** A worktree on `feature/own` from `origin/stack`, with one commit. */
export async function stacked(name: string) {
	const repo = originRepo(name);
	git(repo, "push", "-q", "origin", "main:stack");
	git(repo, "fetch", "-q", "origin");
	const tree = await createWorktree(repo, path.join(scratch, "worktrees"), `own-${name}`, { base: "origin/stack", branch: "feature/own" });
	commit(tree.path, "a.txt", "1", "pr work");
	return { repo, tree };
}
