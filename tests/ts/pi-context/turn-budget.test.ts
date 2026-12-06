import assert from "node:assert/strict";
import { test } from "node:test";
import { BUDGET_STEER, budgetTurns, watchBudget } from "../../../src/llm_prompts/prompts/pi/extensions/pi-context/forks/budget.ts";
import { Registry } from "../../../src/llm_prompts/prompts/pi/extensions/pi-context/registry.ts";

/** A registry holding running fork `a` with `turnLimit`, and a child whose assistant turns `turn()` ends, recording each steer. */
function forkWith(turnLimit?: number, registry = new Registry(), refusal?: () => string | undefined) {
	if (!registry.get("a")) registry.start({ id: "a", name: "a", role: "writer", state: "running", task: "t", startedAt: 1, turnLimit });
	const steered: string[] = [];
	let listener: ((record: any) => void) | undefined;
	watchBudget(registry, "a", { steer: async (text) => (steered.push(text), refusal?.()), watch: (watcher) => ((listener = watcher), () => (listener = undefined)) });
	const turn = async () => (listener?.({ type: "message_end", message: { role: "assistant", stopReason: "toolUse", content: [] } }), await new Promise((done) => setImmediate(done)));
	return { registry, steered, turn };
}

test("a fork is steered once to reply when its turns reach the budget", async () => {
	const { steered, turn } = forkWith(2);
	await turn();
	assert.deepEqual(steered, []);
	await turn();
	assert.deepEqual(steered, [BUDGET_STEER]);
	await turn();
	assert.deepEqual(steered, [BUDGET_STEER]);
});

test("a fork without a budget is never steered", async () => {
	const { steered, turn } = forkWith();
	for (let index = 0; index < 50; index++) await turn();
	assert.deepEqual(steered, []);
});

test("a budget given to a running fork counts from its current turn", async () => {
	const { registry, steered, turn } = forkWith();
	await turn();
	await turn();
	registry.update("a", { turnLimit: budgetTurns(registry, "a", 2) });
	await turn();
	assert.deepEqual(steered, []);
	await turn();
	assert.deepEqual(steered, [BUDGET_STEER]);
});

test("only an assistant message's end counts as a turn", async () => {
	const registry = new Registry();
	registry.start({ id: "a", name: "a", role: "reader", state: "running", task: "t", startedAt: 1, turnLimit: 1 });
	const steered: string[] = [];
	let listener: ((record: any) => void) | undefined;
	watchBudget(registry, "a", { steer: async (text) => void steered.push(text), watch: (watcher) => ((listener = watcher), () => undefined) });
	listener?.({ type: "message_end", message: { role: "user", content: [] } });
	listener?.({ type: "message_update", message: { role: "assistant", content: [] } });
	assert.deepEqual(steered, []);
});

test("a child restart keeps the turns its run already used", async () => {
	const first = forkWith(3);
	await first.turn();
	await first.turn();
	const second = forkWith(undefined, first.registry);
	await second.turn();
	assert.deepEqual(second.steered, [BUDGET_STEER]);
});

test("a refused stop steer is sent again on the next turn", async () => {
	let refused = true;
	const { steered, turn } = forkWith(1, undefined, () => (refused ? "it is not running a prompt" : undefined));
	await turn();
	refused = false;
	await turn();
	await turn();
	assert.deepEqual(steered, [BUDGET_STEER, BUDGET_STEER]);
});
