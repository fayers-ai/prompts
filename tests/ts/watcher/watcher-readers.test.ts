import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { afterEach, describe, test } from "vitest";
import { knownWork } from "../../../src/llm_prompts/prompts/pi/extensions/core/watcher/index.js";
import { registryOf } from "../../../src/llm_prompts/prompts/pi/extensions/pi-context/registry.ts";
import { fileOf, writeFile } from "../../../src/llm_prompts/prompts/pi/extensions/pi-context/work/store.ts";
import { forksAgentDir, loadExtension, tempDir, useEnv } from "../helpers.ts";

const gh = (calls: string[][]) => async (_command: string, args: string[]) => {
	calls.push(args);
	return { code: 0, stdout: JSON.stringify([{ number: 7, title: "Crash when the cache expires" }, { number: 8, title: "Unrelated colour theme" }]), stderr: "", killed: false };
};

async function load(forks: object = {}, pi: object = {}) {
	const cwd = tempDir("repo");
	const ext = await loadExtension("watcher-reads/index", { agentDir: forksAgentDir(forks), pi, ctx: { cwd } });
	await ext.fire("session_start", { reason: "startup" }, ext.ctx);
	return { ext, cwd, known: (source: string, delta: string) => knownWork([{ context: [source] }] as any, delta) };
}

describe("watcher readers", () => {
	const originalFetch = globalThis.fetch;
	useEnv({ MCP_MEMORY_URL: "http://memory.test/mcp" });
	afterEach(() => {
		globalThis.fetch = originalFetch;
		for (const run of registryOf().live()) registryOf().update(run.id, { state: "done" });
	});

	test("work-asks lists the open asks of any session of the repo that match the turn", async () => {
		const { cwd, known } = await load();
		writeFile(fileOf(cwd, "other"), [{ key: "cache-bug", text: "fix the cache expiry crash", status: "doing", at: 1 }, { key: "theme", text: "new colours", status: "queued", at: 1 }, { key: "old", text: "cache cleanup", status: "done", at: 1 }]);
		const text = await known("work-asks", "the cache crash again");
		assert.match(text, /cache-bug: fix the cache expiry crash/);
		assert.doesNotMatch(text, /theme|old/);
	});

	test("forks lists only live forks with no ask", async () => {
		const { cwd, known } = await load();
		const asks = (status: "doing" | "done") => writeFile(fileOf(cwd, "s1"), [{ key: "cache-bug", text: "fix the cache crash", status, at: 1 }]);
		asks("doing");
		registryOf().start({ id: "r1", name: "scout", role: "reader", state: "running", task: "read the cache code", startedAt: 1 });
		registryOf().start({ id: "r2", name: "painter", role: "reader", state: "done", task: "cache colours", startedAt: 1 });
		const listed = await known("forks", "cache");
		assert.match(listed, /scout: read the cache code/);
		assert.doesNotMatch(listed, /painter/);
		registryOf().update("r1", { work: "cache-bug" });
		assert.doesNotMatch(await known("forks", "cache"), /scout/);
		asks("done");
		assert.match(await known("forks", "cache"), /scout: read the cache code/);
	});

	test("turn-waste reports repeated calls, calls that differ only in numbers, consecutive result_fetch offsets and re-read paths", async () => {
		const { known } = await load();
		const call = (name: string, args: object) => `assistant: call ${name} ${JSON.stringify(args)}`;
		const api = (from: number, to: number) => ({ code: `const r = await api("mcp__memory"); return r.slice(${from}, ${to});` });
		const delta = [
			call("codemode", api(0, 1500)),
			"result codemode: ...",
			call("codemode", api(1500, 2600)),
			call("bash", { command: "just" }),
			call("bash", { command: "just" }),
			call("result_fetch", { ref: "r1", offset: 0, limit: 1000 }),
			call("result_fetch", { ref: "r1", offset: 1000, limit: 1000 }),
			call("read", { path: "a.ts" }),
			call("read", { path: "a.ts", offset: 50 }),
			call("read", { path: "b.ts" }),
		].join("\n");
		const text = await known("turn-waste", delta);
		assert.match(text, /^\n\nKnown work:\n/);
		assert.match(text, /codemode called 2 times with arguments that differ only in numbers/);
		assert.match(text, /bash called 2 times with identical arguments/);
		assert.match(text, /result_fetch r1 fetched at consecutive offsets 0, 1000/);
		assert.match(text, /read a\.ts 2 times/);
		assert.doesNotMatch(text, /b\.ts/);
	});

	test("turn-waste gives nothing for a turn without waste", async () => {
		const { known } = await load();
		const delta = ['assistant: call read {"path":"a.ts"}', 'assistant: call read {"path":"b.ts"}', 'assistant: call bash {"command":"ls"}'].join("\n");
		assert.equal(await known("turn-waste", delta), "");
	});

	test("memory-tasks lists the matching task entities of the project holding the directory", async () => {
		const { cwd, known } = await load();
		const calls: string[] = [];
		globalThis.fetch = (async (url: string, init: { body: string }) => {
			calls.push(`${url} ${init.body}`);
			const body = url.endsWith("project-paths") ? { repo: [cwd], global: [] } : [{ entity: "task/cache-fix", content: "fix the cache crash" }, { entity: "feature/cache", content: "cache feature" }];
			return { ok: true, json: async () => body };
		}) as any;
		const text = await known("memory-tasks", "the cache crash");
		assert.match(text, /^\n\nKnown work:\n- task\/cache-fix: fix the cache crash$/);
		assert.match(calls[1], /^http:\/\/memory\.test\/api\/call\/surface-relevant .*"repo"/);
	});

	test("github-issues lists the open issues of the configured repos and asks gh once in ten minutes", async () => {
		const calls: string[][] = [];
		const { known } = await load({ ownRepos: ["github.com/acme/app"] }, { exec: gh(calls) });
		assert.match(await known("github-issues", "cache crash"), /- acme\/app#7: Crash when the cache expires$/);
		await known("github-issues", "cache crash");
		assert.equal(calls.length, 1);
		assert.deepEqual(calls[0].slice(0, 4), ["issue", "list", "--repo", "acme/app"]);
	});

	test("github-issues skips ownRepos entries that are globs or not GitHub owner/repo names", async () => {
		const calls: string[][] = [];
		const { known } = await load({ ownRepos: ["git.example.com/team/app", "github.com/acme/*", "app"] }, { exec: gh(calls) });
		await known("github-issues", "cache crash");
		assert.equal(calls.length, 0);
	});
});

describe("tracked-projects source", () => {
	const originalFetch = globalThis.fetch;
	useEnv({ MCP_MEMORY_URL: "http://memory.test/mcp" });
	afterEach(() => {
		globalThis.fetch = originalFetch;
	});

	test("names the memory project of the folder when its origin repo matches an ownRepos pattern, and is empty otherwise", async () => {
		const tracked = await load({ ownRepos: ["github.com/Acme/*"] });
		execFileSync("git", ["init", "-q"], { cwd: tracked.cwd });
		execFileSync("git", ["remote", "add", "origin", "git@github.com:acme/app.git"], { cwd: tracked.cwd });
		globalThis.fetch = (async () => ({ ok: true, json: async () => ({ app: [tracked.cwd], global: [] }) })) as any;
		assert.match(await tracked.known("tracked-projects", "x"), /Tasks of these projects need an issue or ticket: app$/);
		assert.equal(await (await load({})).known("tracked-projects", "x"), "");
	});

	test("matches a non-GitHub origin by its host and path, or the memory project name itself", async () => {
		const other = await load({ ownRepos: ["Git.Example.com/team/app"] });
		execFileSync("git", ["init", "-q"], { cwd: other.cwd });
		execFileSync("git", ["remote", "add", "origin", "git@git.example.com:team/app.git"], { cwd: other.cwd });
		globalThis.fetch = (async () => ({ ok: true, json: async () => ({ app: [other.cwd], global: [] }) })) as any;
		assert.match(await other.known("tracked-projects", "x"), /: app$/);
		const named = await load({ ownRepos: ["App"] });
		globalThis.fetch = (async () => ({ ok: true, json: async () => ({ app: [named.cwd], global: [] }) })) as any;
		assert.match(await named.known("tracked-projects", "x"), /: app$/);
		const unrelated = await load({ ownRepos: ["other"] });
		globalThis.fetch = (async () => ({ ok: true, json: async () => ({ app: [unrelated.cwd], global: [] }) })) as any;
		assert.equal(await unrelated.known("tracked-projects", "x"), "");
	});
});

describe("watcher source map", () => {
	test("a source registered through one import of the core is read through another", async () => {
		const core = "../../../src/llm_prompts/prompts/pi/extensions/core/watcher/index.js";
		const writer = await import(`${core}?writer`);
		const reader = await import(`${core}?reader`);
		writer.registerSource("shared", async () => "seen");
		assert.match(await reader.knownWork([{ context: ["shared"] }], "x"), /seen/);
	});
});
