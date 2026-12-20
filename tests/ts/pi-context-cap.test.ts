import assert from "node:assert/strict";
import os from "node:os";
import { describe, test } from "vitest";
import { CPU_QUOTA_SHARE, FORK_CPU_WEIGHT, FORK_SLICE, FORK_THREADS, capCommand, forkCapper, TOTAL_CPU_QUOTA_SHARE, withThreadCaps, MEMORY_MAX_SHARE, stopUnit, setUpForkSlice, type SystemctlLauncher } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/cap.ts";

const COMMAND = ["pi", "--mode", "rpc"];
const onLinux = (probe: () => boolean, log: (line: string) => void, launch?: SystemctlLauncher) => forkCapper(probe, log, launch, "linux");

describe("forkCapper", () => {
	test("wraps the command in a scope with the given limits where scopes work", () => {
		const capped = onLinux(() => true, () => undefined)(COMMAND, { memoryMax: "2G", cpuQuota: "150%" }).command;
		assert.match(capped[4], /^--unit=pi-fork-/);
		assert.deepEqual(capped.filter((_, index) => index !== 4 && index !== 5), ["systemd-run", "--user", "--scope", "--quiet", "-p", "MemoryMax=2G", "-p", "OOMPolicy=continue", "-p", "CPUQuota=150%", ...COMMAND]);
	});

	test("defaults to shares of the host's memory and cores", () => {
		const capped = onLinux(() => true, () => undefined)(COMMAND).command;
		assert.ok(capped.includes(`MemoryMax=${Math.floor(os.totalmem() * MEMORY_MAX_SHARE)}`));
		assert.ok(capped.includes(`CPUQuota=${Math.floor(os.availableParallelism() * CPU_QUOTA_SHARE * 100)}%`));
	});

	test("leaves the command uncapped and logs once where scopes do not work", () => {
		const logged: string[] = [];
		let probes = 0;
		const cap = onLinux(() => (probes++, false), (line) => logged.push(line));
		assert.deepEqual(cap(COMMAND, {}).command, COMMAND);
		assert.deepEqual(cap(COMMAND, {}).command, COMMAND);
		assert.equal(probes, 1);
		assert.equal(logged.length, 1);
		assert.match(logged[0], /without a memory or CPU cap/);
	});

	test("neither probes nor logs where the platform is not Linux", () => {
		const cap = forkCapper(() => assert.fail("no probe") as never, (line) => assert.fail(line), undefined, "darwin");
		assert.deepEqual(cap(COMMAND).command, COMMAND);
	});

	test("probes once where scopes work", () => {
		let probes = 0;
		const cap = onLinux(() => (probes++, true), () => undefined);
		cap(COMMAND);
		cap(COMMAND);
		assert.equal(probes, 1);
	});
});

describe("fork slice", () => {
	test("puts each scope in the shared slice and sets its total quota once", () => {
		const prepared: string[] = [];
		const cap = forkCapper(() => true, () => undefined, undefined, "linux", (quota) => prepared.push(quota));
		const first = cap(COMMAND, { totalCpuQuota: "800%" }).command;
		cap(COMMAND, { totalCpuQuota: "800%" });
		assert.ok(first.includes(`--slice=${FORK_SLICE}`));
		assert.deepEqual(prepared, ["800%"]);
	});

	test("defaults the total quota to half the cores", () => {
		const prepared: string[] = [];
		forkCapper(() => true, () => undefined, undefined, "linux", (quota) => prepared.push(quota))(COMMAND);
		assert.deepEqual(prepared, [`${Math.floor(os.cpus().length * TOTAL_CPU_QUOTA_SHARE * 100)}%`]);
	});
});

describe("setUpForkSlice", () => {
	test("starts the slice, sets its quota, and lowers the parent weight", () => {
		const calls: string[][] = [];
		setUpForkSlice("800%", (args) => (calls.push(args), { status: 0 }), () => undefined);
		assert.deepEqual(calls, [
			["--user", "start", FORK_SLICE],
			["--user", "set-property", "--runtime", FORK_SLICE, "CPUQuota=800%"],
			["--user", "set-property", "--runtime", "pi.slice", `CPUWeight=${FORK_CPU_WEIGHT}`],
		]);
	});

	test("logs once and stops on a failure", () => {
		const lines: string[] = [];
		let count = 0;
		setUpForkSlice("800%", () => (count++, { status: 1, error: "denied" }), (line) => lines.push(line));
		assert.equal(count, 1);
		assert.equal(lines.length, 1);
		assert.match(lines[0], /denied/);
	});
});

describe("withThreadCaps", () => {
	test("sets each thread variable but keeps one the user set", () => {
		const env = withThreadCaps({ OMP_NUM_THREADS: "16" }, 2);
		assert.equal(env.OMP_NUM_THREADS, "16");
		for (const name of ["OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"]) assert.equal(env[name], "2");
	});
});

describe("scope release", () => {
	const unitOf = (command: string[]) => command[4].slice("--unit=".length);

	test("stops the named unit once, however often it is released", async () => {
		const stopped: string[][] = [];
		const launch: SystemctlLauncher = async (args) => (stopped.push(args), { status: 0, stderr: "" });
		const capped = onLinux(() => true, () => undefined, launch)(COMMAND);
		await capped.release();
		await capped.release();
		assert.deepEqual(stopped, [["--user", "stop", `${unitOf(capped.command)}.scope`]]);
	});

	test("gives each fork its own unit", () => {
		const cap = onLinux(() => true, () => undefined);
		assert.notEqual(unitOf(cap(COMMAND).command), unitOf(cap(COMMAND).command));
	});

	test("releases nothing where the command is uncapped", async () => {
		const launch: SystemctlLauncher = async () => assert.fail("no unit to stop") as never;
		await onLinux(() => false, () => undefined, launch)(COMMAND).release();
	});

	test("ignores a unit that is already gone and warns on any other failure", async () => {
		const logged: string[] = [];
		await stopUnit("pi-fork-a", async () => ({ status: 5, stderr: "Failed to stop pi-fork-a.scope: Unit pi-fork-a.scope not loaded." }), (line) => logged.push(line));
		assert.equal(logged.length, 0);
		await stopUnit("pi-fork-a", async () => ({ status: 1, stderr: "Access denied\n" }), (line) => logged.push(line));
		assert.deepEqual(logged, ["pi-context: could not stop pi-fork-a: Access denied"]);
	});
});

describe("forkSettings threads", () => {
	test("falls back to the default unless threads is a positive integer", async () => {
		const { forkSettings } = await import("../../src/llm_prompts/prompts/pi/extensions/pi-context/forks/settings.ts");
		const threadsFor = (threads: unknown) => forkSettings({ getSettings: () => ({ llmPrompts: { forks: { threads } } }) } as never).threads;
		assert.equal(threadsFor(2), 2);
		for (const bad of [0, -1, 1.5, "4", undefined]) assert.equal(threadsFor(bad), FORK_THREADS);
	});
});

test("the test run's default fork capper leaves a command alone, so no test touches the real systemd", () => {
	const command = ["node", "child.js"];
	assert.deepEqual(capCommand(command, { totalCpuQuota: "100%" }).command, command);
});
