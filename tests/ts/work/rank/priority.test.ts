import assert from "node:assert/strict";
import fs from "node:fs";
import { afterEach, beforeEach, describe, test } from "vitest";
import { tempDir, useEnv } from "../../helpers.ts";
import { runner } from "../../../../src/llm_prompts/prompts/pi/extensions/pi-context/work/proc/runner.ts";
import { fakeRunner } from "../fakes/runner.ts";
import { load, storedFile } from "../helpers.ts";

describe("work queue priority", () => {
	useEnv({ PI_CONTEXT_CHILD: undefined });
	let calls: string[][] = [];
	let scores: Record<string, number | null> = {};
	let broken = false;
	const fake = fakeRunner(tempDir("work-fake"));
	beforeEach(() => {
		calls = [];
		scores = {};
		broken = false;
		fake.install();
		const inner = runner.execFile;
		runner.execFile = (async (command: string, args: string[], options: object) => {
			if (command !== "fai-prompts" || args[0] !== "issue" || args[1] !== "priority") return (inner as any)(command, args, options);
			calls.push(args);
			if (broken) throw new Error("down");
			return { stdout: JSON.stringify(Object.fromEntries(args.slice(2).map((ref) => [ref, scores[ref] ?? null]))), stderr: "" };
		}) as unknown as typeof runner.execFile;
	});
	afterEach(() => fake.restore());

	async function queue(keys: string[], issues: Record<string, string>) {
		const loaded = await load(1);
		for (const key of keys) await loaded.work({ action: "add", key, text: `fix ${key}` });
		const file = storedFile(loaded.agentDir, "s1");
		const stored = JSON.parse(fs.readFileSync(file, "utf8"));
		for (const row of stored.rows) if (issues[row.key]) row.links = [{ ref: issues[row.key], kind: "issue" }];
		fs.writeFileSync(file, JSON.stringify(stored));
		return loaded;
	}
	const order = (text: string) => text.split("\n").filter((line) => line.startsWith("queued")).map((line) => line.split(":")[0].split(" ")[1]);

	test("list and the next queued ask follow the score of the linked issue, highest first, unscored last in queue order", async () => {
		scores = { "o/r#11": 10, "o/r#12": 50, "o/r#13": 50 };
		const { work } = await queue(["a", "b", "c", "d", "e", "f"], { b: "o/r#11", c: "o/r#12", d: "o/r#13", e: "o/r#14" });
		assert.deepEqual(order(await work({ action: "list" })), ["c", "d", "b", "e", "f"]);
		assert.match(await work({ action: "done", key: "a" }), /Next queued: c\./);
	});

	test("scores are cached, so a second list reads nothing", async () => {
		scores = { "o/r#21": 10 };
		const { work } = await queue(["a", "b", "c"], { b: "o/r#21", c: "o/r#22" });
		await work({ action: "list" });
		await work({ action: "list" });
		assert.equal(calls.length, 1);
	});

	test("a manual move wins over the score", async () => {
		scores = { "o/r#31": 10, "o/r#32": 50 };
		const { work } = await queue(["a", "b", "c"], { b: "o/r#31", c: "o/r#32" });
		assert.deepEqual(order(await work({ action: "list" })), ["c", "b"]);
		assert.equal(await work({ action: "move", key: "b" }), "queue: b, c");
		assert.deepEqual(order(await work({ action: "list" })), ["b", "c"]);
	});

	test("queue order stays where no ask has a linked issue or the score read fails", async () => {
		const first = await queue(["a", "b", "c"], {});
		assert.deepEqual(order(await first.work({ action: "list" })), ["b", "c"]);
		assert.equal(calls.length, 0);
		broken = true;
		const second = await queue(["a", "b", "c"], { b: "o/r#41", c: "o/r#42" });
		assert.deepEqual(order(await second.work({ action: "list" })), ["b", "c"]);
	});
});
