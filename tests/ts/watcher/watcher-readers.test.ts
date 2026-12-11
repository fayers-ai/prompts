import assert from "node:assert/strict";
import { afterEach, describe, test } from "node:test";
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

	test("forks lists the live forks with the ask they staff", async () => {
		const { cwd, known } = await load();
		writeFile(fileOf(cwd, "s1"), [{ key: "cache-bug", text: "fix the cache crash", status: "doing", at: 1 }]);
		registryOf().start({ id: "r1", name: "scout", role: "reader", state: "running", task: "read the cache code", work: "cache-bug", startedAt: 1 });
		registryOf().start({ id: "r2", name: "painter", role: "reader", state: "done", task: "cache colours", startedAt: 1 });
		const text = await known("forks", "cache");
		assert.match(text, /scout: cache-bug: read the cache code/);
		assert.doesNotMatch(text, /painter/);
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
		const { known } = await load({ issueRepos: ["acme/app"] }, { exec: gh(calls) });
		assert.match(await known("github-issues", "cache crash"), /- acme\/app#7: Crash when the cache expires$/);
		await known("github-issues", "cache crash");
		assert.equal(calls.length, 1);
		assert.deepEqual(calls[0].slice(0, 4), ["issue", "list", "--repo", "acme/app"]);
	});
});

describe("tracked-projects source", () => {
	test("names the configured projects whose tasks need an issue or ticket, and is empty where none is set", async () => {
		const { known } = await load({ trackedProjects: ["acme", "infra"] });
		assert.match(await known("tracked-projects", "x"), /Tasks of these projects need an issue or ticket: acme, infra/);
		assert.equal(await (await load({})).known("tracked-projects", "x"), "");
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
