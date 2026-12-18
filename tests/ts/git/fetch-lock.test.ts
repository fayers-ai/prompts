import assert from "node:assert/strict";
import { execFileSync, spawn, type ChildProcess } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { afterEach, test } from "vitest";
import { withFetchLock } from "../../../src/llm_prompts/prompts/pi/extensions/core/git/fetch-lock.js";

const dirs: string[] = [];
const holders: ChildProcess[] = [];
afterEach(() => {
	for (const holder of holders.splice(0)) holder.kill();
	for (const dir of dirs.splice(0)) fs.rmSync(dir, { recursive: true, force: true });
});

const sh = (cwd: string, ...args: string[]) => execFileSync("git", args, { cwd, encoding: "utf8" });

/** A clone of a bare remote, so `git fetch -q --prune origin` runs for real. */
const clone = () => {
	const root = fs.mkdtempSync(path.join(os.tmpdir(), "fetch-lock-"));
	dirs.push(root);
	sh(root, "init", "-q", "--bare", "remote.git");
	sh(root, "clone", "-q", "remote.git", "repo");
	return path.join(root, "repo");
};

const exec = (cwd: string, argv: string[], signal?: AbortSignal) =>
	new Promise<{ code: number; out: string }>((resolve) => {
		const child = spawn(argv[0], argv.slice(1), { cwd, signal });
		let out = "";
		child.stdout.on("data", (d) => (out += d));
		child.stderr.on("data", (d) => (out += d));
		child.on("error", (e) => resolve({ code: 1, out: out + e.message }));
		child.on("close", (code) => resolve({ code: code ?? 1, out }));
	});
const git = (cwd: string, args: string[], signal?: AbortSignal) => exec(cwd, ["git", ...args], signal);

/** Holds the Python fetch lock of the repository, as a Python fetcher does, until killed. */
const holdLock = async (repo: string) => {
	const lock = path.join(repo, ".git", "fai-fetch.lock");
	const holder = spawn("python3", ["-c", "import fcntl,sys,time\nf=open(sys.argv[1],'a')\nfcntl.flock(f,fcntl.LOCK_EX)\nprint('held',flush=True)\ntime.sleep(60)", lock]);
	holders.push(holder);
	await new Promise((resolve) => holder.stdout!.once("data", resolve));
	return holder;
};

test("a fetch waits while another process holds the fetch lock", async () => {
	const repo = clone();
	const holder = await holdLock(repo);
	let done = false;
	const fetched = withFetchLock(git, exec)(repo, ["fetch", "-q", "--prune", "origin"]).then((ran) => ((done = true), ran));
	await new Promise((resolve) => setTimeout(resolve, 700));
	assert.equal(done, false);
	holder.kill();
	assert.equal((await fetched).code, 0);
});

test("a fetch still runs when the lock cannot be taken in time", async () => {
	const repo = clone();
	await holdLock(repo);
	const ran = await withFetchLock(git, exec, { waitSeconds: 0.3 })(repo, ["fetch", "-q", "--prune", "origin"]);
	assert.equal(ran.code, 0);
});

test("a fetch runs unlocked when python3 cannot even be started", async () => {
	const calls: string[][] = [];
	const throws = async () => {
		throw new Error("spawn python3 ENOENT");
	};
	await withFetchLock(async (_cwd, args) => (calls.push(args), { code: 0, out: "" }), throws)("/r", ["fetch", "origin"]);
	assert.deepEqual(calls, [["fetch", "origin"]]);
});

test("a fetch runs unlocked when python3 is missing", async () => {
	const repo = clone();
	const calls: string[][] = [];
	const noPython = async (_cwd: string, argv: string[]) => (argv[0] === "python3" ? { code: 1, out: "spawn python3 ENOENT" } : { code: 0, out: "" });
	const ran = await withFetchLock(async (_cwd, args) => (calls.push(args), { code: 0, out: "ok" }), noPython)(repo, ["fetch", "-q", "origin"]);
	assert.deepEqual(ran, { code: 0, out: "ok" });
	assert.deepEqual(calls, [["fetch", "-q", "origin"]]);
});

test("a fetch outside a repository leaves no lock file behind", async () => {
	const dir = fs.mkdtempSync(path.join(os.tmpdir(), "fetch-lock-none-"));
	dirs.push(dir);
	const ran = await withFetchLock(git, exec)(dir, ["fetch", "-q", "origin"]);
	assert.notEqual(ran.code, 0);
	assert.deepEqual(fs.readdirSync(dir), []);
});

test("a fetch failure is reported as git's own result", async () => {
	const repo = clone();
	const ran = await withFetchLock(git, exec)(repo, ["fetch", "-q", "nowhere"]);
	assert.notEqual(ran.code, 0);
});

test("other git commands pass straight through", async () => {
	const calls: string[][] = [];
	const exec2 = async () => {
		throw new Error("no exec");
	};
	await withFetchLock(async (_cwd, args) => (calls.push(args), { code: 0, out: "" }), exec2)("/r", ["status"]);
	assert.deepEqual(calls, [["status"]]);
});

test("every git fetch of the writer-fork code goes through the fetch lock", () => {
	const root = path.join(__dirname, "../../../src/llm_prompts/prompts");
	const merge = fs.readFileSync(path.join(root, "pi/extensions/pi-context/merge.ts"), "utf8");
	assert.match(merge, /withFetchLock\(/);
	assert.doesNotMatch(merge, /makeLanding\(\{\s*git: \(cwd, args, signal\) => run\("git"/);
	const fork = fs.readFileSync(path.join(root, "claude-code/mods/fai/hooks/agents/fork.js"), "utf8");
	assert.match(fork, /withFetchLock\(/);
});
