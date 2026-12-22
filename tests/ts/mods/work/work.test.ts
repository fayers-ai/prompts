import assert from "node:assert/strict";
import { execFileSync, spawnSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { test } from "vitest";
import { loadMod } from "../../mod-helpers.ts";

function fakeSession(config: object, prState = () => "OPEN") {
	const noop = async () => {};
	const $ = {
		tool: { register: noop },
		command: { register: noop },
		fs: { read: async () => JSON.stringify(config), write: noop },
		env: { get: async () => undefined },
		process: {
			run: async (argv: string[]) => (argv[0] === "gh" ? { exitCode: 0, stdout: JSON.stringify({ state: prState() }) } : { exitCode: 0, stdout: argv[0] === "mktemp" ? "/tmp/mock-claim" : "" }),
		},
		session: { id: async () => "session", root: async () => "/repo", usage: async () => ({ context: { percent: 10 } }), messages: async () => [], surface: async () => ({}), append: noop },
		model: { complete: async () => ({ isAnswered: true, text: "{}" }) },
		ui: { invalidate: () => {}, toast: (_text: string) => {} },
		clock: { now: async () => 0, after: () => ({ cancel: () => {} }) },
	};
	return $;
}

async function session(config: object = { maxWork: 1 }, prState?: () => string, $ = fakeSession(config, prState)) {
	const mod = await loadMod("index.js");
	await Promise.all(mod.fire("session.start", $, {}));
	const call = async (tool: string, input: object) => (await Promise.all(mod.fire("tool.call", $, { tool, ...input }))).find((each) => "result" in each).result;
	const work = (input: object) => call("mcp__fai__work", input);
	const ask = (input: object) => call("mcp__fai__asks", input);
	const submit = async (text: string) => (await Promise.all(mod.fire("prompt.submit", $, { text })))[0];
	const turn = async () => Promise.all(mod.fire("turn.complete", $, { agentId: "main", answer: "" }));
	const fire = (input: object) => Promise.all(mod.fire("classic.PostToolUse", $, input));
	return { work, ask, submit, turn, fire };
}

/** A session of the Claude Code process `pid`, whose claim files are real files under `state`. */
function claimSession(state: string, pid: number, write?: (file: string, text: string) => Promise<void>) {
	const $ = fakeSession({ maxWork: 1 });
	const gh = $.process.run;
	$.env.get = (async (name: string) => (name === "XDG_STATE_HOME" ? state : undefined)) as typeof $.env.get;
	$.fs.write = (write ?? (async (file: string, text: string) => {
		fs.writeFileSync(file, text);
	})) as typeof $.fs.write;
	$.process.run = async (argv: string[]) => {
		if (["mkdir", "mktemp", "mv", "rm"].includes(argv[0])) return { exitCode: 0, stdout: execFileSync(argv[0], argv.slice(1), { encoding: "utf8" }) };
		if (argv[0] !== "sh") return gh(argv);
		if (argv[2] === "echo $PPID") return { exitCode: 0, stdout: `${pid}\n` };
		if (argv[3] === "sh" && argv[4]?.endsWith("/llm-prompts/work/claims")) return { exitCode: 0, stdout: execFileSync(argv[0], argv.slice(1), { encoding: "utf8" }) };
		return gh(argv);
	};
	$.session.id = async () => `session-${pid}`;
	return session({}, undefined, $);
}

test("a claim write failure does not stop the session from starting", async () => {
	const $ = fakeSession({ maxWork: 1 });
	$.fs.write = async () => { throw new Error("disk full"); };
	const toasts: string[] = [];
	$.ui.toast = (text: string) => { toasts.push(text); };
	const { work } = await session({}, undefined, $);
	assert.match(toasts[0], /Cannot clear stale work claims: disk full/);
	assert.match(await work({ action: "add", key: "mine", text: "fix it", ref: "acme/lib#9", kind: "issue" }), /disk full/);
});

test("an issue a live session's open ask links is refused to another session until that ask ends", async () => {
	const state = fs.mkdtempSync(path.join(os.tmpdir(), "fai-claims-"));
	try {
		const ref = "acme/lib#9";
		const first = await claimSession(state, process.pid);
		const second = await claimSession(state, process.ppid);
		const held = `acme/lib#9 is already held by session session-${process.pid}, ask mine. Pick another issue`;
		await first.work({ action: "add", key: "mine", text: "fix it", ref, kind: "issue" });
		assert.equal(await second.work({ action: "add", key: "theirs", text: "fix it", ref, kind: "issue" }), held);
		assert.equal(await second.work({ action: "list" }), "no asks");
		await second.work({ action: "add", key: "theirs", text: "fix it" });
		assert.equal(await second.work({ action: "link", key: "theirs", ref, kind: "issue" }), held);
		assert.equal(await second.work({ action: "list" }), "DOING theirs: fix it");
		await first.work({ action: "done", key: "mine" });
		assert.equal(await second.work({ action: "link", key: "theirs", ref, kind: "issue" }), "linked theirs to acme/lib#9.");
	} finally {
		fs.rmSync(state, { recursive: true });
	}
});

test("a malformed claim line does not hide another live claim", async () => {
	const state = fs.mkdtempSync(path.join(os.tmpdir(), "fai-claims-"));
	try {
		const first = await claimSession(state, process.pid);
		const second = await claimSession(state, process.ppid);
		await first.work({ action: "add", key: "mine", text: "fix it", ref: "acme/lib#9", kind: "issue" });
		const file = path.join(state, "llm-prompts/work/claims", `${process.pid}.json`);
		fs.writeFileSync(file, `{invalid\n${fs.readFileSync(file, "utf8")}`);
		assert.equal(await second.work({ action: "add", key: "theirs", text: "fix it", ref: "acme/lib#9", kind: "issue" }), `acme/lib#9 is already held by session session-${process.pid}, ask mine. Pick another issue`);
	} finally {
		fs.rmSync(state, { recursive: true });
	}
});

test("a queued ask holds no issue, and starting it is refused while another session works the issue", async () => {
	const state = fs.mkdtempSync(path.join(os.tmpdir(), "fai-claims-"));
	try {
		const input = { text: "fix it", ref: "acme/lib#9", kind: "issue" };
		const first = await claimSession(state, process.pid);
		await first.work({ action: "add", key: "busy", text: "other work" });
		assert.match(await first.work({ action: "add", key: "mine", ...input }), /^queued mine/);
		const second = await claimSession(state, process.ppid);
		assert.equal(await second.work({ action: "add", key: "theirs", ...input }), "started theirs (1/1)");
		await first.work({ action: "done", key: "busy" });
		assert.equal(await first.work({ action: "start", key: "mine" }), `acme/lib#9 is already held by session session-${process.ppid}, ask theirs. Pick another issue`);
		await second.work({ action: "done", key: "theirs" });
		assert.equal(await first.work({ action: "start", key: "mine" }), "started mine (1/1)");
	} finally {
		fs.rmSync(state, { recursive: true });
	}
});

test("a claim remains visible while its owner publishes an update", async () => {
	const state = fs.mkdtempSync(path.join(os.tmpdir(), "fai-claims-"));
	try {
		const ref = "acme/lib#9";
		let duringWrite: (() => Promise<void>) | undefined;
		const first = await claimSession(state, process.pid, async (file, text) => {
			fs.writeFileSync(file, "");
			await duringWrite?.();
			fs.writeFileSync(file, text);
		});
		const second = await claimSession(state, process.ppid);
		await first.work({ action: "add", key: "mine", text: "fix it", ref, kind: "issue" });
		let result = "";
		duringWrite = async () => { result = await second.work({ action: "add", key: "theirs", text: "fix it", ref, kind: "issue" }); };
		await first.work({ action: "done", key: "mine" });
		assert.equal(result, `acme/lib#9 is already held by session session-${process.pid}, ask mine. Pick another issue`);
	} finally {
		fs.rmSync(state, { recursive: true });
	}
});

test("a new session clears claims left by a dead session with its reused pid", async () => {
	const state = fs.mkdtempSync(path.join(os.tmpdir(), "fai-claims-"));
	try {
		const dir = path.join(state, "llm-prompts/work/claims");
		fs.mkdirSync(dir, { recursive: true });
		fs.writeFileSync(path.join(dir, `${process.ppid}.json`), JSON.stringify({ session: "old", held: [{ key: "old", ref: "acme/lib#9" }] }) + "\n");
		await claimSession(state, process.ppid);
		const other = await claimSession(state, process.pid);
		assert.equal(await other.work({ action: "add", key: "mine", text: "fix it", ref: "acme/lib#9", kind: "issue" }), "started mine (1/1)");
	} finally {
		fs.rmSync(state, { recursive: true });
	}
});

test("an ask of an ended session holds no issue", async () => {
	const state = fs.mkdtempSync(path.join(os.tmpdir(), "fai-claims-"));
	try {
		const input = { action: "add", key: "mine", text: "fix it", ref: "acme/lib#9", kind: "issue" };
		await (await claimSession(state, spawnSync("true").pid)).work(input);
		assert.equal(await (await claimSession(state, process.pid)).work(input), "started mine (1/1)");
	} finally {
		fs.rmSync(state, { recursive: true });
	}
});

test("the work tool queues an ask at the cap and names the next queued one when the doing ask ends", async () => {
	const { work } = await session();
	assert.equal(await work({ action: "add", key: "fix-login", text: "fix the login" }), "started fix-login (1/1)");
	assert.equal(await work({ action: "add", key: "add-tabs", text: "add tabs" }), "queued add-tabs. Tell the user: We're already working on 1 things: fix-login. I've queued add-tabs and will start it when one finishes.");
	assert.match(await work({ action: "start", key: "add-tabs" }), /^at the cap of 1/);
	assert.equal(await work({ action: "done", key: "fix-login" }), "done fix-login. Next queued: add-tabs. Start it now.");
	assert.equal(await work({ action: "list" }), "QUEUED add-tabs: add tabs");
});

test("an ask waits on the user only while a pinned ask is open", async () => {
	const { work, ask } = await session();
	await work({ action: "add", key: "fix-login", text: "fix the login" });
	assert.match(await work({ action: "wait", key: "fix-login" }), /no pinned ask is open/);
	await ask({ action: "add", text: "pick a provider" });
	assert.equal(await work({ action: "wait", key: "fix-login" }), "waiting on the user: fix-login.");
});

test("the status shortcut shows the work groups with the pinned asks", async () => {
	const { work, ask, submit } = await session({ maxWork: 2 });
	await work({ action: "add", key: "fix-login", text: "fix the login" });
	await ask({ action: "add", text: "pick a provider" });
	const { drop } = await submit("status");
	assert.match(drop, / \| work 1\/2 \| doing: \| fix-login: fix the login \| queued: none \| waiting on you: \| ask \S+: pick a provider$/);
});

test("an ask waiting on its PR ends once the PR merges, with a note on the next prompt", async () => {
	let state = "OPEN";
	const { work, submit, turn } = await session({ maxWork: 1 }, () => state);
	await work({ action: "add", key: "fix-login", text: "fix the login", ref: "https://github.com/acme/app/pull/7" });
	assert.equal(await work({ action: "wait", key: "fix-login", on: "pr" }), "waiting on CI, review or merge: fix-login.");
	await turn();
	assert.equal(await work({ action: "list" }), "WAITING fix-login: fix the login\n  pr acme/app#7");
	state = "MERGED";
	await turn();
	assert.equal(await work({ action: "list" }), "no asks");
	const submitted = await submit("next");
	assert.ok(submitted.context.includes("work: done fix-login, its PRs merged."));
});

test("an ask with only an issue link waits on the issue and is started to close out once it closes", async () => {
	let state = "OPEN";
	const { work, submit, turn } = await session({ maxWork: 1 }, () => state);
	await work({ action: "add", key: "upstream-fix", text: "wait for the upstream fix", ref: "https://github.com/acme/lib/issues/9" });
	assert.equal(await work({ action: "wait", key: "upstream-fix", on: "pr" }), "waiting on its issues to close: upstream-fix.");
	await turn();
	assert.equal(await work({ action: "list" }), "WAITING upstream-fix: wait for the upstream fix\n  issue acme/lib#9");
	state = "CLOSED";
	await turn();
	assert.equal(await work({ action: "list" }), "DOING upstream-fix: wait for the upstream fix\n  issue acme/lib#9");
	const submitted = await submit("next");
	assert.ok(submitted.context.includes("work: started upstream-fix to close it out, its issues closed. MUST end it with work done or work drop, or pick up the fix."));
});

test("an ask cannot wait on an issue that is already closed", async () => {
	const { work } = await session({ maxWork: 1 }, () => "CLOSED");
	await work({ action: "add", key: "upstream-fix", text: "wait for the upstream fix", ref: "https://github.com/acme/lib/issues/9" });
	assert.equal(await work({ action: "wait", key: "upstream-fix", on: "pr" }), "upstream-fix: acme/lib#9 did not read open.");
});

const opened = (command: string) => ({ tool_name: "Bash", tool_input: { command }, tool_response: { stdout: "#7: opened as a draft https://github.com/fayers-ai/prompts/pull/7\n" } });

test("a contribute open links its PR to the one doing ask", async () => {
	const { work, fire } = await session({ maxWork: 2 });
	await work({ action: "add", key: "fix-login", text: "fix the login" });
	await fire(opened("fai-prompts contribute open --repo fayers-ai/prompts --closes 3"));
	assert.match(await work({ action: "list" }), /pr fayers-ai\/prompts#7/);
});

test("a contribute open links no PR while two asks are doing", async () => {
	const { work, fire } = await session({ maxWork: 2 });
	await work({ action: "add", key: "fix-login", text: "fix the login" });
	await work({ action: "add", key: "add-tabs", text: "add tabs" });
	await fire(opened("fai-prompts contribute open --repo fayers-ai/prompts"));
	assert.doesNotMatch(await work({ action: "list" }), /#7/);
});
