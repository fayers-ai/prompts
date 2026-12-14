import "../helpers.ts";
import assert from "node:assert/strict";
import { test } from "node:test";
import { BUDGET_STEER, budgetTurns, startTurns, TEAM_TURNS, WRAP_UP_TURNS, watchBudget, wrapUpSteer, wrapUpTurns } from "../../../src/llm_prompts/prompts/pi/extensions/pi-context/forks/budget.ts";
import { Registry } from "../../../src/llm_prompts/prompts/pi/extensions/pi-context/registry.ts";

/** A registry holding running fork `a` with `turnLimit`, and a child whose assistant turns `turn()` ends, recording each steer. */
function forkWith(turnLimit?: number, registry = new Registry(), refusal?: () => string | undefined, run: Partial<Parameters<Registry["start"]>[0]> = {}) {
	if (!registry.get("a")) registry.start({ id: "a", name: "a", role: "reader", state: "running", task: "t", startedAt: 1, turnLimit, ...run });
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

test("a writer on its own branch is told to wrap up and push once when its budget nears its end", async () => {
	const tree = { repo: "r", path: "p", branch: "b", base: "main", snapshot: "s", own: true };
	const { steered, turn } = forkWith(WRAP_UP_TURNS + 2, undefined, undefined, { role: "writer", tree });
	await turn();
	assert.deepEqual(steered, []);
	await turn();
	await turn();
	assert.deepEqual(steered, [wrapUpSteer(WRAP_UP_TURNS, true)]);
});

test("a writer with a large budget is told to wrap up with 40% of it left, and the steer orders sync, pr-review, ready", async () => {
	assert.equal(wrapUpTurns(10), WRAP_UP_TURNS);
	assert.equal(wrapUpTurns(40), 16);
	const tree = { repo: "r", path: "p", branch: "b", base: "main", snapshot: "s", own: true };
	const { steered, turn } = forkWith(40, undefined, undefined, { role: "writer", tree });
	for (let index = 0; index < 23; index++) await turn();
	assert.deepEqual(steered, []);
	await turn();
	assert.deepEqual(steered, [wrapUpSteer(16, true)]);
	const text: string = wrapUpSteer(16, true);
	assert.ok(text.indexOf("contribute sync") < text.indexOf("pr-review") && text.indexOf("pr-review") < text.indexOf("contribute ready"));
});

test("a writer with a budget under the wrap-up threshold is told to commit on its first turn", async () => {
	const { steered, turn } = forkWith(3, undefined, undefined, { role: "writer" });
	await turn();
	assert.deepEqual(steered, [wrapUpSteer(2, false)]);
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

test("a team fork started without a budget gets the default team budget, and other roles none", () => {
	assert.equal(startTurns("team", undefined), TEAM_TURNS);
	assert.equal(startTurns("team", 5), 5);
	assert.equal(startTurns("writer", undefined), undefined);
});

test("a writer given a short budget late in its run is not told to wrap up on its next turn", async () => {
	const tree = { repo: "r", path: "p", branch: "b", base: "main", snapshot: "s", own: true };
	const { registry, steered, turn } = forkWith(undefined, undefined, undefined, { role: "writer", tree, turnsUsed: 57 });
	registry.update("a", { turnLimit: budgetTurns(registry, "a", 15) });
	await turn();
	assert.deepEqual(steered, []);
	for (let index = 0; index < 6; index++) await turn();
	assert.deepEqual(steered, [wrapUpSteer(8, true)]);
});

test("the publish steer defers to the task's own instructions", () => {
	const text: string = wrapUpSteer(16, true);
	assert.ok(text.includes("publish as your task says"));
	assert.ok(text.includes("Your task's own instructions win over this note."));
});
