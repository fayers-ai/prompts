import assert from "node:assert/strict";
import { test } from "vitest";
import { loadMod } from "../../mod-helpers.ts";

function fakeSession(config: object, prState = () => "OPEN") {
	const noop = async () => {};
	const $ = {
		tool: { register: noop },
		command: { register: noop },
		fs: { read: async () => JSON.stringify(config) },
		env: { get: async () => undefined },
		process: {
			run: async (argv: string[]) => (argv[0] === "gh" ? { exitCode: 0, stdout: JSON.stringify({ state: prState() }) } : { exitCode: 0, stdout: "" }),
		},
		session: { root: async () => "/repo", usage: async () => ({ context: { percent: 10 } }), messages: async () => [], surface: async () => ({}), append: noop },
		model: { complete: async () => ({ isAnswered: true, text: "{}" }) },
		ui: { invalidate: () => {}, toast: () => {} },
		clock: { now: async () => 0, after: () => ({ cancel: () => {} }) },
	};
	return $;
}

async function session(config: object = { maxWork: 1 }, prState?: () => string) {
	const mod = await loadMod("index.js");
	const $ = fakeSession(config, prState);
	await Promise.all(mod.fire("session.start", $, {}));
	const call = async (tool: string, input: object) => (await Promise.all(mod.fire("tool.call", $, { tool, ...input }))).find((each) => "result" in each).result;
	const work = (input: object) => call("mcp__fai__work", input);
	const ask = (input: object) => call("mcp__fai__asks", input);
	const submit = async (text: string) => (await Promise.all(mod.fire("prompt.submit", $, { text })))[0];
	const turn = async () => Promise.all(mod.fire("turn.complete", $, { agentId: "main", answer: "" }));
	const fire = (input: object) => Promise.all(mod.fire("classic.PostToolUse", $, input));
	return { work, ask, submit, turn, fire };
}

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
