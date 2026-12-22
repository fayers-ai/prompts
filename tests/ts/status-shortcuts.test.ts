import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { describe, test } from "vitest";
import { loadExtension, tempDir, useEnv } from "./helpers.ts";
import { WRITER_ETA_KEY, writeTable } from "./eta/table-file.ts";

const GIT = "## main...origin/main [ahead 2, behind 1]\n M a.ts\n?? b.ts\n";

async function load({ git = { stdout: GIT, code: 0 }, asks = [] as string[], cwd = tempDir("status-repo"), forks = {} as object } = {}) {
	const agentDir = tempDir("status-agent");
	fs.mkdirSync(path.join(agentDir, "pi-context"));
	fs.writeFileSync(path.join(agentDir, "pi-context", "forks.json"), JSON.stringify({ maxWork: 2, ...forks }));
	const ext = await loadExtension("llm-prompts/status-shortcuts", { agentDir, pi: { exec: async () => ({ stderr: "", killed: false, truncated: false, ...git }) } });
	const work = await loadExtension("work", { agentDir });
	const entries = asks.map((text, index) => ({ type: "custom", customType: "pending-asks", data: { action: "add", id: `a${index + 1}`, text } }));
	const ctx = ext.makeCtx({ cwd, sessionManager: { getBranch: () => entries, getSessionId: () => "s1" } as any });
	const track = (params: object) => work.callTool("work", params, ctx);
	return { ext, ctx, track, shown: () => ctx.notices.at(-1)![0] };
}

const withForks = async (forks: object[], run: () => Promise<unknown>) => {
	const registry = Symbol.for("pi-context.registry");
	(globalThis as any)[registry] = { live: () => forks, all: () => forks };
	try {
		await run();
	} finally {
		delete (globalThis as any)[registry];
	}
};

describe("status shortcuts", () => {
	useEnv({ PI_CONTEXT_CHILD: undefined });
	const bin = tempDir("status-bin");
	fs.writeFileSync(path.join(bin, "fai-prompts"), `#!/bin/sh\necho '${JSON.stringify({ source: "gh-pr o/r#1", condition: "timeout", fields: { state: "OPEN", merged: "false" } })}'\nexit 124\n`, { mode: 0o755 });
	fs.writeFileSync(path.join(bin, "gh"), "#!/bin/sh\necho ok\n", { mode: 0o755 });
	useEnv(() => ({ PATH: `${bin}${path.delimiter}${process.env.PATH}` }));
	let state: string;
	useEnv(() => ({ XDG_STATE_HOME: (state = tempDir("status-state")) }));

	test("status shows the ETA and the type source of a fork that has an estimate", async () => {
		writeTable(state);
		const { ext, ctx, track, shown } = await load();
		await track({ action: "add", key: "fix-x", text: "fix x" });
		const forks = [{ name: "w", state: "running", task: "t", work: "fix-x", startedAt: Date.now(), turnsUsed: 0, eta: { key: WRITER_ETA_KEY, p80Minutes: 20 } }];
		await withForks(forks, () => ext.fire("input", { text: "status", source: "interactive" }, ctx));
		assert.match(shown(), /fix-x: fix x \(forks: w running eta ~12-20m ~1\.2M, type fix from work\)/);
	});

	test("status shows the work cap of the projects entry holding the cwd", async () => {
		const cwd = tempDir("status-repo");
		const { ext, ctx, track, shown } = await load({ cwd, forks: { projects: { [fs.realpathSync(cwd)]: { maxWork: 4 } } } });
		await track({ action: "add", key: "a", text: "fix a" });
		await ext.fire("input", { text: "status", source: "interactive" }, ctx);
		assert.match(shown(), /^work 1\/4$/m);
	});

	test("status counts a waiting ask with a running fork toward the cap, as the cap check does", async () => {
		const { ext, ctx, track, shown } = await load({ asks: ["ok?"] });
		await track({ action: "add", key: "a", text: "fix a" });
		await track({ action: "wait", key: "a" });
		await withForks([{ name: "w", state: "running", task: "t", work: "a", startedAt: Date.now(), turnsUsed: 0 }], () => ext.fire("input", { text: "status", source: "interactive" }, ctx));
		assert.match(shown(), /^work 1\/2$/m);
	});

	test("status shows git, the work count, and the doing, queued and waiting asks, with only the asks that wait on the user beside the pinned asks", async () => {
		const { ext, ctx, track, shown } = await load({ asks: ["ok to push?"] });
		await track({ action: "add", key: "a", text: "fix a" });
		await track({ action: "add", key: "d", text: "pick d" });
		await track({ action: "wait", key: "d" });
		await track({ action: "add", key: "e", text: "ship e", ref: "https://github.com/o/r/pull/1" });
		await track({ action: "wait", key: "e", on: "pr" });
		await track({ action: "add", key: "b", text: "fix b" });
		await track({ action: "add", key: "c", text: "fix c" });
		await ext.fire("input", { text: "status", source: "interactive" }, ctx);
		assert.equal(shown(), "git: main [ahead 2, behind 1], 2 dirty\nwork 2/2\ndoing:\n  a: fix a\n  b: fix b\nqueued:\n  c: fix c\nwaiting on you:\n  d: pick d\n  ask a1: ok to push?\nwaiting on CI, review or merge:\n  e: ship e");
		assert.deepEqual(ext.pi.sent, []);
	});

	test("status lists a finished blocked-on-user fork with an unread digest under waiting on you", async () => {
		const { ext, ctx, shown } = await load();
		const registry = Symbol.for("pi-context.registry");
		(globalThis as any)[registry] = { live: () => [], all: () => [{ name: "ask-b", state: "blocked", task: "t", unread: "ASK: A?" }, { name: "seen-c", state: "blocked", task: "t" }, { name: "ok-a", state: "done", task: "t" }] };
		try {
			await ext.fire("input", { text: "status", source: "interactive" }, ctx);
		} finally {
			delete (globalThis as any)[registry];
		}
		assert.match(shown(), /waiting on you:\n  fork ask-b blocked-on-user/);
		assert.doesNotMatch(shown(), /ok-a|seen-c/);
	});

	test("status lists each live fork under the ask it is named after, else under the ask its task names, else on its own", async () => {
		const { ext, ctx, track, shown } = await load();
		await track({ action: "add", key: "fix-x", text: "fix x" });
		await track({ action: "add", key: "scan", text: "scan" });
		const forks = [
			{ name: "scan", state: "running", task: "fix-x too" },
			{ name: "helper", state: "landing", task: "help with fix-x." },
			{ name: "other", state: "running", task: "fix-x-2 only" },
		];
		await withForks(forks, () => ext.fire("input", { text: "status", source: "interactive" }, ctx));
		assert.match(shown(), /doing:\n  fix-x: fix x \(forks: helper landing\)\n  scan: scan \(forks: scan running\)\n  fork other running\n/);
		assert.deepEqual(ext.pi.sent, []);
	});

	test("with no asks, status says none in each group", async () => {
		const { ext, ctx, shown } = await load();
		await ext.fire("input", { text: "status", source: "interactive" }, ctx);
		assert.match(shown(), /work 0\/2\ndoing: none\nqueued: none\nwaiting on you: none$/);
	});

	test("the bare word status or asks is answered without starting a turn", async () => {
		const { ext, ctx, shown } = await load({ asks: ["ok to push?"] });
		assert.deepEqual(await ext.fire("input", { text: "Status?", source: "interactive" }, ctx), { action: "handled" });
		assert.match(shown(), /git: main/);
		assert.deepEqual(await ext.fire("input", { text: "asks", source: "interactive" }, ctx), { action: "handled" });
		assert.match(shown(), /a1: ok to push\?/);
		assert.equal(await ext.fire("input", { text: "board", source: "interactive" }, ctx), undefined);
		assert.deepEqual(ext.pi.sent, []);
	});

	test("the /status command shows the live forks and the work asks without starting a turn", async () => {
		const { ext, ctx, track, shown } = await load();
		await track({ action: "add", key: "a", text: "fix a" });
		await withForks([{ name: "bg", state: "running", task: "other" }], () => ext.runCommand("status", "", ctx));
		assert.match(shown(), /doing:\n {2}a: fix a\n {2}fork bg running/);
		assert.deepEqual(ext.pi.sent, []);
	});
});
