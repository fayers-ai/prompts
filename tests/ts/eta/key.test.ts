import assert from "node:assert/strict";
import { describe, test } from "vitest";
import { etaKeyOf, etaText, isOverdue, staffEta, startEta, teamEta } from "../../../src/llm_prompts/prompts/pi/extensions/pi-context/eta/key.ts";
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
		assert.equal(etaText(table, { key, p80Minutes: 20 }, 0, 60_000), "eta ~12-20m ~1.2M");
	});

	test("shows one number where p50 and p80 minutes round the same", () => {
		const close: EtaTable = { ...table, rows: { '["role","writer"]': { runs: 9, at: { "0": { ...table.rows['["role","writer"]'].at["0"], minutes: { p50: 12.4, p80: 12.45 } } } } } };
		assert.equal(etaText(close, { key }, 0, 0), "eta ~12m ~1.2M");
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

	test("leaves out a queued fork, which has not started", () => {
		const queued = { ...forks[1], queued: { message: "", resume: false }, startedAt: -60 * 60_000 };
		assert.equal(staffEta(table, rows[0], rows, [queued], 0), "");
	});

	test("is empty when no live fork staffs the ask", () => {
		assert.equal(staffEta(table, rows[0], rows, [forks[0], forks[2]], 0), "");
	});
});

describe("size and elapsed time in the ETA", () => {
	const point = (m: number) => ({ minutes: { p50: m, p80: m * 2 }, turns: { p50: m, p80: m * 2 }, tokens: { p50: m * 100, p80: m * 200 } });
	const row = (after?: Record<string, ReturnType<typeof point>>) => ({ runs: 9, chars: 1000, at: { "0": point(10) }, ...(after && { after }) });
	const base = { version: 1 as const, checkpoints: [0], sizeSlope: { writer: 0.5 } };
	const plain: EtaTable = { ...base, rows: { '["role","writer"]': row() } };
	const timed: EtaTable = { ...base, minuteCheckpoints: [1, 30], rows: { '["role","writer"]': row({ "1": point(9), "30": point(4) }) } };
	const key = { type: "fix", typeSource: "work" as const, role: "writer", agent: null, model: null };

	test("startEta keeps the task length and scales the start estimate by it", () => {
		const eta = startEta({ role: "writer", model: undefined }, "fix", undefined, plain, "x".repeat(4000));
		assert.deepEqual([eta.chars, eta.minutes], [4000, 20]);
	});

	test("past the p80 minutes etaText shows a number where the table has elapsed-time data and OVERDUE where it has not", () => {
		const eta = { key, minutes: 10, p80Minutes: 20 };
		assert.match(etaText(timed, eta, 0, 25 * 60_000), /^eta ~[\d-]+m/);
		assert.equal(etaText(plain, eta, 0, 25 * 60_000), "eta over p80");
		assert.deepEqual([isOverdue(timed, eta, 25 * 60_000), isOverdue(plain, eta, 25 * 60_000), isOverdue(plain, eta, 5 * 60_000)], [false, true, false]);
	});

	test("past the last minute point of the elapsed-time data the fork is overdue", () => {
		const eta = { key, minutes: 10, p80Minutes: 20 };
		assert.deepEqual([isOverdue(timed, eta, 25 * 60_000), isOverdue(timed, eta, 31 * 60_000)], [false, true]);
		assert.equal(etaText(timed, eta, 0, 31 * 60_000), "eta over p80");
	});

	test("a team is over p80 where a live member is overdue", () => {
		const team: any = { name: "t", role: "team", state: "running", startedAt: 0, eta: { key, p80Minutes: 20 } };
		const member = (state: string) => ({ name: "m", role: "writer", state, startedAt: 0, eta: { key, p80Minutes: 5 } }) as any;
		assert.equal(teamEta(plain, team, [member("running")], 10 * 60_000), "eta over p80");
		assert.match(teamEta(plain, team, [member("done")], 10 * 60_000), /^eta ~/);
	});

	test("a team and the forks of an ask show the highest p80 of the live ones next to the longest p50", () => {
		const spread = (p50: number, p80: number) => ({ ...point(1), minutes: { p50, p80 } });
		const wide: EtaTable = { ...plain, rows: { '["role","writer"]': { runs: 9, at: { "0": spread(40, 50) } }, '["role","reader"]': { runs: 9, at: { "0": spread(30, 90) } } } };
		const readerKey = { ...key, role: "reader", type: "reader" };
		const team: any = { name: "t", role: "team", state: "running", startedAt: 0, eta: { key } };
		const member: any = { name: "m", role: "reader", state: "running", startedAt: 0, work: "bug", eta: { key: readerKey } };
		assert.match(teamEta(wide, team, [member], 0), /^eta ~40-90m/);
		const rows = [{ key: "bug", text: "t", status: "doing" as const, at: 1 }];
		const own: any = { ...team, work: "bug" };
		assert.match(staffEta(wide, rows[0], rows, [own, member], 0), /^eta ~40-90m/);
	});

	test("a team shows the longest of its own estimate and its live members' estimates", () => {
		const reader = { ...key, role: "reader", type: "reader" };
		const table: EtaTable = { ...plain, rows: { ...plain.rows, '["role","reader"]': { runs: 9, at: { "0": point(50) } } } };
		const team: any = { name: "t", role: "team", state: "running", startedAt: 0, eta: { key } };
		const member = (state: string, role = reader) => ({ name: "m", role: "reader", state, startedAt: 0, eta: { key: role } }) as any;
		assert.match(teamEta(table, team, [member("running")], 0), /^eta ~50-100m/);
		assert.match(teamEta(table, team, [member("done")], 0), /^eta ~10-20m/);
		assert.match(teamEta(table, team, [], 0), /^eta ~10-20m/);
		const queued = { ...member("running"), queued: { message: "", resume: false }, startedAt: -60 * 60_000 };
		assert.match(teamEta(table, team, [queued], 0), /^eta ~10-20m/);
	});
});
