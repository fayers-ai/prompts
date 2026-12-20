import assert from "node:assert/strict";
import { basename, join } from "node:path";
import { afterAll, test } from "vitest";
import { loadExtension, restoreMocks, useMemoryFs } from "./helpers.ts";

const forkFrom = (source: string, target: string) => ({ getSessionFile: () => join(target, `fork-of-${basename(source)}`) });

const memory = useMemoryFs();
const root = memory.root;

async function load() {
	memory.write(join(root, "s.jsonl"), "{}");
	return loadExtension("llm-prompts/cd", {
		agentDir: join(root, "agent"),
		mocks: { "@earendil-works/pi-coding-agent": { SessionManager: { forkFrom } } },
		ctx: { cwd: root, sessionManager: { getSessionFile: () => join(root, "s.jsonl"), getCustomSessionDir: () => undefined } },
	});
}

afterAll(restoreMocks);

test("change_dir moves after the turn and continues", async () => {
	const ext = await load();
	await ext.callTool("change_dir", { path: "/" });
	await ext.fire("agent_settled", { aborted: false });
	await ext.runCommand("cd", "/");
	assert.deepEqual(ext.pi.sent, [["/cd /", { expandPromptTemplates: true }]]);
	assert.deepEqual(ext.ctx.switched, [join("/", "fork-of-s.jsonl")]);
	assert.deepEqual(ext.ctx.continued, []);
	assert.deepEqual(ext.ctx.continuedMessages, [[{ customType: "session-continue", content: "Directory changed. Continue the task.", display: false }, { deliverAs: "followUp", triggerTurn: true }]]);
});

test("/cd refuses to move while a background fork is live", async () => {
	const key = Symbol.for("pi-context.registry");
	(globalThis as any)[key] = { live: () => [{ name: "a" }] };
	try {
		const ext = await load();
		await ext.runCommand("cd", "/");
		assert.deepEqual(ext.ctx.switched, []);
		assert.match(ext.ctx.notices[0][0], /background forks a are still running.*fork_cancel/);
	} finally {
		delete (globalThis as any)[key];
	}
});

test("/cd marks the switch for the prompt-cache stabilizer, and a cancelled switch clears the mark", async () => {
	const flag = Symbol.for("llm-prompts.cd-switch");
	const store = globalThis as unknown as Record<symbol, { switching?: boolean } | undefined>;
	try {
		const ext = await load();
		let during: boolean | undefined;
		ext.ctx.switchSession = async () => {
			during = store[flag]?.switching;
			return { cancelled: true };
		};
		await ext.runCommand("cd", "/");
		assert.equal(during, true);
		assert.equal(store[flag]?.switching, false);
	} finally {
		delete store[flag];
	}
});
