import assert from "node:assert/strict";
import fs from "node:fs";
import { afterEach, describe, test } from "node:test";
import { forksAgentDir, tempDir, useEnv } from "./helpers.ts";
import { gateUngatedChild } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/forks/child-gate.ts";
import { Slots, SLOT_POLL } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/forks/slots.ts";

SLOT_POLL.ms = 100;
const tick = () => new Promise((resolve) => setTimeout(resolve, 150));
const writer = { name: "writer", writes: true } as any;

describe("gateUngatedChild", () => {
	let dir: string;
	useEnv(() => ({ PI_CONTEXT_SLOTS_DIR: (dir = tempDir("slots")), PI_CONTEXT_GATED: undefined }));
	afterEach(() => fs.rmSync(dir, { recursive: true }));

	const start = (agentDir: string, role = writer) => {
		const handlers: Record<string, (event: unknown, ctx: unknown) => unknown> = {};
		gateUngatedChild({ on: (name: string, handler: any) => (handlers[name] = handler) } as any, role, agentDir);
		return handlers;
	};

	test("a child whose parent did not take a slot waits for one before its session starts", async () => {
		const agentDir = forksAgentDir({ maxLive: 1 });
		let end!: () => void;
		const held = new Slots(() => 1).run(() => new Promise<void>((resolve) => (end = resolve)));
		let started = false;
		const running = Promise.resolve(start(agentDir).session_start({}, {})).then(() => (started = true));
		await tick();
		assert.equal(started, false);
		end();
		await held;
		await running;
		assert.equal(started, true);
	});

	test("a child whose parent took a slot starts at once", async () => {
		process.env.PI_CONTEXT_GATED = "1";
		const agentDir = forksAgentDir({ maxLive: 1 });
		assert.deepEqual(start(agentDir), {});
	});
});
