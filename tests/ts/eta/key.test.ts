import assert from "node:assert/strict";
import { describe, test } from "vitest";
import { etaKeyOf, etaText, staffEta, startEta } from "../../../src/llm_prompts/prompts/pi/extensions/pi-context/eta/key.ts";
import type { EtaTable } from "../../../src/llm_prompts/prompts/pi/extensions/pi-context/eta/table.ts";

const run = { role: "writer", agent: "reviewer", model: "m1" };
const types = ["fix=fix", "feat=feature"];

describe("etaKeyOf", () => {
	test("the type of the ask comes first", () => {
		assert.deepEqual(etaKeyOf({ ...run, own: { branch: "x/fix-foo" } }, "docs", types), { type: "docs", typeSource: "work", role: "writer", agent: "reviewer", model: "m1" });
	});

	test("a branch segment that starts with a prefix gives the type", () => {
		assert.equal(etaKeyOf({ ...run, own: { branch: "x/fix-foo" } }, undefined, types).type, "fix");
		assert.equal(etaKeyOf({ ...run, own: { branch: "feat/foo" } }, undefined, types).typeSource, "branch");
		assert.equal(etaKeyOf({ ...run, own: { branch: "x/fixture" } }, undefined, types).typeSource, "role");
	});

	test("the agent, else the role, is the type without an ask type or a branch type", () => {
		assert.deepEqual(etaKeyOf({ role: "reader", model: undefined }, undefined, undefined), { type: "reader", typeSource: "role", role: "reader", agent: null, model: null });
		assert.equal(etaKeyOf(run, undefined, types).type, "reviewer");
	});
});

const table: EtaTable = { version: 1, checkpoints: [0], rows: { '["role","writer"]': { runs: 9, at: { "0": { minutes: { p50: 12.4, p80: 20 }, turns: { p50: 40, p80: 60 }, tokens: { p50: 1_200_000, p80: 2_000_000 } } } } } };

describe("etaText", () => {
	const key = etaKeyOf({ role: "writer", model: undefined }, "fix", undefined);

	test("shows the remaining minutes and the estimated tokens", () => {
		assert.equal(etaText(table, { key, p80Minutes: 20 }, 0, 60_000), "eta ~12m ~1.2M");
	});

	test("says over p80 once the fork has run longer than the p80 minutes", () => {
		assert.equal(etaText(table, { key, p80Minutes: 20 }, 0, 21 * 60_000), "eta over p80");
	});

	test("is empty without a table row", () => {
		assert.equal(etaText(undefined, { key, p80Minutes: 20 }, 0, 0), "");
		assert.equal(etaText(table, undefined, 0, 0), "");
	});
});

describe("startEta", () => {
	test("keeps the key and the minutes the table gives at turn 0", () => {
		assert.deepEqual(startEta({ role: "writer", model: undefined }, "fix", undefined, table), { key: { type: "fix", typeSource: "work", role: "writer", agent: null, model: null }, minutes: 12.4, p80Minutes: 20 });
	});

	test("keeps only the key without a table row", () => {
		assert.deepEqual(startEta({ role: "reader", model: undefined }, undefined, undefined, table), { key: { type: "reader", typeSource: "role", role: "reader", agent: null, model: null } });
	});
});

describe("staffEta", () => {
	const eta = { key: { type: "fix", typeSource: "work" as const, role: "writer", agent: null, model: null }, p80Minutes: 20 };
	const rows = [{ key: "bug", text: "t", status: "doing" as const, at: 1 }];
	const forks: any[] = [{ name: "a", task: "t", work: "bug", state: "done", eta, startedAt: 0 }, { name: "b", task: "t", work: "bug", state: "running", eta, startedAt: 0, turnsUsed: 0 }, { name: "c", task: "t", work: "other", state: "running", eta, startedAt: 0 }];

	test("words the ETA of the live fork that staffs the ask", () => {
		assert.equal(staffEta(table, rows[0], rows, forks, 0), etaText(table, eta, 0, 0));
		assert.match(staffEta(table, rows[0], rows, forks, 0), /^eta ~/);
	});

	test("keeps the overdue warning over a positive ETA, and ranks by unrounded minutes", () => {
		const staff: any[] = [forks[1], { ...forks[1], name: "late", startedAt: -21 * 60_000 }];
		assert.equal(staffEta(table, rows[0], rows, staff, 0), "eta over p80");
		assert.equal(staffEta(table, rows[0], rows, [...staff].reverse(), 0), "eta over p80");
		const close: EtaTable = { ...table, rows: { ...table.rows, '["role","reader"]': { runs: 9, at: { "0": { minutes: { p50: 12.45, p80: 20 }, turns: { p50: 5, p80: 9 }, tokens: { p50: 100_000, p80: 200_000 } } } } } };
		const reader = { key: { type: "reader", typeSource: "role" as const, role: "reader", agent: null, model: null }, p80Minutes: 20 };
		const pair: any[] = [{ ...forks[1], name: "q", eta: reader }, forks[1]];
		assert.equal(staffEta(close, rows[0], rows, pair, 0), etaText(close, reader, 0, 0));
		assert.equal(staffEta(close, rows[0], rows, [...pair].reverse(), 0), etaText(close, reader, 0, 0));
	});

	test("is empty when no live fork staffs the ask", () => {
		assert.equal(staffEta(table, rows[0], rows, [forks[0], forks[2]], 0), "");
	});
});
