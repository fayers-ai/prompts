import "../../helpers.ts";
import assert from "node:assert/strict";
import { join } from "node:path";
import { test } from "node:test";
import { Background } from "../../../../src/llm_prompts/prompts/pi/extensions/pi-context/background.ts";
import { Registry } from "../../../../src/llm_prompts/prompts/pi/extensions/pi-context/registry.ts";
import { RpcChild } from "../../../../src/llm_prompts/prompts/pi/extensions/pi-context/runner.ts";

/** A background holding running fork `a`, attached to a child that finished its prompt and refuses steers. */
function idleFork() {
	const registry = new Registry();
	registry.start({ id: "a", name: "a", role: "writer", state: "running", task: "t", startedAt: 1 });
	const background = new Background({ sendMessage: () => undefined, appendEntry: () => undefined } as any, registry);
	background.attach("a", { idle: true, steer: async () => "it is not running a prompt", watch: () => () => undefined });
	return { registry, background };
}

test("a steer to a fork whose child finished its prompt is queued as its next task", async () => {
	const { registry, background } = idleFork();
	assert.match((await background.steer("a", "go on", { turns: 5, priority: "urgent" })) ?? "", /queued the message for fork a/);
	assert.deepEqual([registry.get("a")?.next, registry.get("a")?.nextTurns, registry.get("a")?.nextPriority], ["go on", 5, "urgent"]);
});

test("a child is idle and holds no steers as soon as its turn settles, before its final response is fetched", async () => {
	const child = RpcChild.start({ command: [process.execPath, join(import.meta.dirname, "../../fixtures/rpc-stub.mjs")], args: [], cwd: process.cwd() });
	let atSettle: boolean[] | undefined;
	child.watch((record) => record.type === "agent_settled" && (atSettle = [child.idle, child.holding]));
	await child.prompt("burst");
	child.kill();
	assert.deepEqual(atSettle, [true, false]);
});
