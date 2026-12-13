import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { describe, mock, test } from "node:test";
import { tempDir, useEnv } from "../helpers.ts";
import { lookupEta, readTable, tableFile, type EtaTable } from "../../../src/llm_prompts/prompts/pi/extensions/pi-context/eta/table.ts";

const golden = JSON.parse(fs.readFileSync(path.join(import.meta.dirname, "../../fixtures/eta/table.json"), "utf8")) as EtaTable;
const key = { type: "reviewer", role: "writer", agent: "reviewer", model: "m1" };

useEnv(() => ({ XDG_STATE_HOME: tempDir("state") }));

describe("task ETA lookup", () => {
	test("the key's own row answers at the nearest checkpoint at or below the turns", () => {
		assert.deepEqual(lookupEta(golden, key, 7), { ...golden.rows['["key","reviewer","writer","reviewer","m1"]'].at["5"], level: "key", checkpoint: 5, runs: 6 });
		assert.equal(lookupEta(golden, key, 1000)?.checkpoint, 5);
		assert.equal(lookupEta(golden, key, 3)?.checkpoint, 0);
	});

	test("turns between two checkpoints interpolate the remaining work linearly", () => {
		const left = lookupEta(golden, key, 1)!;
		assert.equal(left.checkpoint, 0);
		assert.ok(Math.abs(left.minutes.p50 - (6 - (6 - 4.67) / 5)) < 1e-9);
		assert.ok(Math.abs(left.tokens.p50 - (37200 - (37200 - 21700) / 5)) < 1e-6);
		assert.ok(Math.abs(left.turns.p80 - (30 - 1)) < 1e-9);
	});

	test("an unknown key falls back to type+role+model, type+role, then role", () => {
		assert.equal(lookupEta(golden, { ...key, agent: "other" }, 0)?.level, "model");
		assert.equal(lookupEta(golden, { ...key, agent: "other", model: "m9" }, 0)?.level, "type");
		assert.equal(lookupEta(golden, { type: "x", role: "writer", agent: null, model: null }, 12)?.level, "role");
		assert.equal(lookupEta(golden, { type: "x", role: "writer", agent: null, model: null }, 12)?.checkpoint, 10);
	});

	test("a key with no row anywhere has no answer", () => {
		assert.equal(lookupEta(golden, { type: "x", role: "none", agent: null, model: null }, 0), undefined);
	});

	test("the table file sits next to the actuals file and a missing one reads as undefined", () => {
		assert.equal(readTable(), undefined);
		fs.mkdirSync(path.dirname(tableFile()), { recursive: true });
		fs.writeFileSync(tableFile(), JSON.stringify(golden));
		assert.deepEqual(readTable(), golden);
	});

	test("an unchanged table file is read once however often the panel asks, and a rewritten one is read again", () => {
		fs.mkdirSync(path.dirname(tableFile()), { recursive: true });
		fs.writeFileSync(tableFile(), JSON.stringify(golden));
		const read = mock.method(fs, "readFileSync");
		try {
			for (let i = 0; i < 20; i++) assert.deepEqual(readTable(), golden);
			assert.equal(read.mock.callCount(), 1);
			fs.writeFileSync(tableFile(), JSON.stringify({ ...golden, checkpoints: [0] }));
			assert.deepEqual(readTable()?.checkpoints, [0]);
			fs.rmSync(tableFile());
			assert.equal(readTable(), undefined);
		} finally {
			read.mock.restore();
		}
	});
});
