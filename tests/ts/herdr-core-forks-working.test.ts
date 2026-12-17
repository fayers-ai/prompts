import assert from "node:assert/strict";
import { afterEach, beforeEach, test } from "vitest";
import { loadExtension, useEnv } from "./helpers.ts";
import { registryOf } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/registry.ts";

const registry = registryOf();
const fork = (id: string) => registry.start({ id, name: id, role: "reader", state: "running", task: "t", startedAt: 1 });
const end = (id: string) => registry.update(id, { state: "done" });

useEnv({ HC_TERMINAL_ID: "t1" });

const written: string[] = [];
const realWrite = process.stdout.write;
let shutdown: (() => Promise<unknown>) | undefined;

const states = () => written.map((chunk) => /7501;state=(\w+)/.exec(chunk)?.[1]);
const tick = () => new Promise((resolve) => setTimeout(resolve, 5));

async function load() {
	let idle = true;
	const ext = await loadExtension("llm-prompts/herdr-core-forks-working");
	const ctx = ext.makeCtx({ isIdle: () => idle } as any);
	await ext.fire("session_start", {}, ctx);
	shutdown = () => ext.fire("session_shutdown", {}, ctx);
	return {
		run: async () => ((idle = false), await ext.fire("agent_start", {}, ctx)),
		settle: async () => ((idle = true), await ext.fire("agent_settled", {}, ctx), await tick()),
	};
}

beforeEach(async () => {
	await shutdown?.();
	shutdown = undefined;
	registry.restore([]);
	written.length = 0;
	process.stdout.write = ((chunk: unknown) => (String(chunk).includes("7501;") && written.push(String(chunk)), true)) as typeof process.stdout.write;
});
afterEach(() => {
	process.stdout.write = realWrite;
});

test("forks that run while main is idle report working until the last one ends", async () => {
	await load();
	fork("a");
	fork("b");
	end("a");
	end("b");
	assert.deepEqual(states(), ["working", "idle"]);
});

test("main settling while a fork runs reports working again, and the fork's end reports idle", async () => {
	const main = await load();
	await main.run();
	fork("a");
	await main.settle();
	end("a");
	assert.deepEqual(states(), ["working", "idle"]);
});

test("a fork that ends while main runs leaves the report to main", async () => {
	const main = await load();
	fork("a");
	await main.run();
	end("a");
	assert.deepEqual(states(), ["working"]);
});

test("nothing is reported outside a herdr-core terminal", async () => {
	delete process.env.HC_TERMINAL_ID;
	await load();
	fork("a");
	end("a");
	assert.deepEqual(written, []);
});
