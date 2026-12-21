import assert from "node:assert/strict";
import { execFileSync, spawn, spawnSync } from "node:child_process";
import { once } from "node:events";
import { existsSync, mkdirSync, mkdtempSync, readdirSync, rmSync, utimesSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "vitest";
import { isPiSessionVar, sweepStaleTempRoots } from "./clean-env.ts";

test("clean-env drops the pi session vars and keeps the test opt-in vars", () => {
	const inherited = { PI_CONTEXT_CHILD: "/handshake.json", PI_SUBAGENT_PARENT_SESSION: "parent", PI_SESSION_FILE: "/session.jsonl" };
	const seen = execFileSync(process.execPath, ["--import", join(import.meta.dirname, "clean-env.ts"), "-e", "console.log(JSON.stringify(process.env))"], {
		env: { ...process.env, ...inherited, PI_CONTEXT_INTEGRATION: "1" },
		encoding: "utf8",
	});
	const childEnv = JSON.parse(seen);
	assert.deepEqual(Object.keys(childEnv).filter(isPiSessionVar), []);
	assert.equal(childEnv.PI_CONTEXT_INTEGRATION, "1");
});

test("clean-env drops every PI_ var a pi session may set, not only the known ones", () => {
	const inherited = { PI_CONTEXT_ROLE: "team", PI_CONTEXT_WORK_FILE: "/work.json", PI_SOME_NEW_VAR: "1" };
	const seen = execFileSync(process.execPath, ["--import", join(import.meta.dirname, "clean-env.ts"), "-e", "console.log(JSON.stringify(process.env))"], {
		env: { ...process.env, ...inherited },
		encoding: "utf8",
	});
	const childEnv = JSON.parse(seen);
	for (const name of Object.keys(inherited)) assert.equal(childEnv[name], undefined, name);
});

test("a git repo a test inits ignores the GIT_DIR that git rebase --exec exports from a linked worktree", () => {
	const root = mkdtempSync(join(tmpdir(), "clean-env-git-"));
	const caller = join(root, "caller");
	const env = { ...Object.fromEntries(Object.entries(process.env).filter(([name]) => !name.startsWith("GIT_"))), GIT_CONFIG_GLOBAL: "/dev/null", GIT_CONFIG_NOSYSTEM: "1" };
	const git = (...args: string[]) => execFileSync("git", ["-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", "-c", "user.name=t", "-c", "user.email=t@example.com", ...args], { cwd: root, env });
	git("init", "-q", caller);
	git("-C", caller, "commit", "-q", "--allow-empty", "-m", "one");
	git("-C", caller, "worktree", "add", "-q", "--detach", join(root, "linked"), "HEAD");
	const config = () => execFileSync("git", ["config", "--file", join(caller, ".git", "config"), "core.bare"], { encoding: "utf8", env }).trim();
	const repo = join(root, "repo");
	const init = `require("node:child_process").execFileSync("git", ["init", "-q", ${JSON.stringify(repo)}])`;
	execFileSync(process.execPath, ["--import", join(import.meta.dirname, "clean-env.ts"), "-e", init], {
		env: { ...env, GIT_DIR: join(caller, ".git", "worktrees", "linked") },
	});
	assert.equal(config(), "false");
	assert.ok(existsSync(join(repo, ".git")));
	rmSync(root, { recursive: true });
});

test("clean-env opts the test process and its children out of telemetry", () => {
	const { LLM_PROMPTS_NO_TELEMETRY: _drop, ...inherited } = process.env;
	const seen = execFileSync(process.execPath, ["--import", join(import.meta.dirname, "clean-env.ts"), "-e", "console.log(process.env.LLM_PROMPTS_NO_TELEMETRY)"], { env: inherited, encoding: "utf8" });
	assert.equal(seen.trim(), "1");
});

test("a test file run without the clean-env import still drops the pi session vars once it loads the helpers", () => {
	const inherited = { PI_CONTEXT_CHILD: "/handshake.json", PI_CONTEXT_ROLE: "team", PI_CONTEXT_WORKTREE: "/real/worktree" };
	const helpers = JSON.stringify(join(import.meta.dirname, "helpers.ts"));
	const seen = execFileSync(process.execPath, ["--input-type=module", "-e", `await import(${helpers}); console.log(JSON.stringify(process.env))`], {
		env: { ...process.env, ...inherited },
		encoding: "utf8",
	});
	assert.deepEqual(Object.keys(JSON.parse(seen)).filter(isPiSessionVar), []);
});

test("a temp dir a test makes is removed when its process exits", () => {
	const made = execFileSync(process.execPath, ["--import", join(import.meta.dirname, "clean-env.ts"), "-e", "const fs = require('node:fs'), os = require('node:os'), path = require('node:path'); console.log(fs.mkdtempSync(path.join(os.tmpdir(), 'leak-')))"], { encoding: "utf8" }).trim();
	assert.ok(made.startsWith(tmpdir()), made);
	assert.equal(existsSync(made), false);
});

test("a temp dir a test makes is removed when its process is terminated", async () => {
	const child = spawn(process.execPath, ["--import", join(import.meta.dirname, "clean-env.ts"), "-e", "const fs = require('node:fs'), os = require('node:os'), path = require('node:path'); console.log(fs.mkdtempSync(path.join(os.tmpdir(), 'leak-'))); setTimeout(() => {}, 60_000)"], { stdio: ["ignore", "pipe", "inherit"] });
	const [line] = (await once(child.stdout, "data")) as [Buffer];
	const made = line.toString().trim();
	child.kill("SIGTERM");
	const [, signal] = await once(child, "exit");
	assert.equal(signal, "SIGTERM");
	assert.ok(made.startsWith(tmpdir()), made);
	assert.equal(existsSync(made), false);
});

test("a temp root left by a dead or day-old run is swept at start", () => {
	const base = mkdtempSync(join(tmpdir(), "sweep-"));
	try {
		const dead = spawnSync(process.execPath, ["-e", ""]);
		const names = [`llm-prompts-tests-${dead.pid}-abc`, `llm-prompts-tests-${process.pid}-abc`, "llm-prompts-tests-oldname", "other"];
		for (const name of names) mkdirSync(join(base, name, "sub"), { recursive: true });
		const old = new Date(Date.now() - 25 * 60 * 60 * 1000);
		utimesSync(join(base, "llm-prompts-tests-oldname"), old, old);
		sweepStaleTempRoots(base);
		assert.deepEqual(readdirSync(base).sort(), [`llm-prompts-tests-${process.pid}-abc`, "other"].sort());
	} finally {
		rmSync(base, { recursive: true, force: true });
	}
});
