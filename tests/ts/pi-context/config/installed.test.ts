import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { test } from "node:test";
import { tempDir } from "../../helpers.ts";
import { installedValue, maintenanceOn, projectPath } from "../../../../src/llm_prompts/prompts/pi/extensions/pi-context/installed.ts";
import { maxWork } from "../../../../src/llm_prompts/prompts/pi/extensions/pi-context/fork.ts";

const git = (cwd: string, ...args: string[]) => execFileSync("git", args, { cwd, stdio: "ignore" });

function agentWith(forks: object): string {
	const dir = tempDir("installed-agent");
	fs.mkdirSync(path.join(dir, "pi-context"));
	fs.writeFileSync(path.join(dir, "pi-context", "forks.json"), JSON.stringify(forks));
	return dir;
}

function repoWithWorktree(): { repo: string; worktree: string } {
	const repo = fs.realpathSync(tempDir("installed-repo"));
	git(repo, "init", "-q");
	git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "init");
	const worktree = path.join(fs.realpathSync(tempDir("installed-wt")), "wt");
	git(repo, "worktree", "add", "-q", worktree);
	return { repo, worktree };
}

test("projectPath maps a linked worktree path to its primary checkout and keeps other paths", () => {
	const { repo, worktree } = repoWithWorktree();
	fs.mkdirSync(path.join(worktree, "src"));
	assert.equal(projectPath(path.join(worktree, "src", "new.ts")), path.join(repo, "src", "new.ts"));
	assert.equal(projectPath(path.join(repo, "src")), path.join(repo, "src"));
	const plain = fs.realpathSync(tempDir("installed-plain"));
	assert.equal(projectPath(path.join(plain, "a", "b")), path.join(plain, "a", "b"));
});

test("installedValue takes the value of the longest projects key holding the path, else the top-level value", () => {
	const { repo, worktree } = repoWithWorktree();
	const agentDir = agentWith({ maxWork: 3, projects: { [repo]: { maxWork: 5, maxFileLines: 300 }, [path.join(repo, "sub")]: { maxWork: 7 } } });
	assert.equal(installedValue("maxWork", agentDir, worktree), 5);
	assert.equal(installedValue("maxWork", agentDir, path.join(worktree, "sub", "x.py")), 7);
	assert.equal(installedValue("maxFileLines", agentDir, path.join(repo, "sub", "x.py")), 300);
	assert.equal(installedValue("maxWork", agentDir, tempDir("installed-other")), 3);
	assert.equal(installedValue("maxWork", agentDir), 3);
	assert.equal(maxWork(agentDir, worktree), 5);
	assert.equal(maxWork(agentDir), 3);
});

test("maintenanceOn holds in the real path of a maintenanceDir reached through a symlink", () => {
	const real = fs.realpathSync(tempDir("installed-real"));
	const link = path.join(tempDir("installed-link"), "repo");
	fs.symlinkSync(real, link);
	const agentDir = agentWith({ maintenance: true, maintenanceDir: link });
	assert.equal(maintenanceOn(path.join(real, "src"), agentDir), true);
	assert.equal(maintenanceOn(tempDir("installed-outside"), agentDir), false);
});
