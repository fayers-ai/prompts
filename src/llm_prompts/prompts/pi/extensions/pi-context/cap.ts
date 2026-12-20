// Starts a fork's process inside a systemd user scope that caps its memory and CPU, with every process it starts.
import { spawn, spawnSync } from "node:child_process";
import { randomUUID } from "node:crypto";
import os from "node:os";

/** Share of the host's memory one fork may use. */
export const MEMORY_MAX_SHARE = 0.25;
/** Share of the host's cores one fork may use. */
export const CPU_QUOTA_SHARE = 0.5;
/** Share of the host's cores all forks together may use. */
export const TOTAL_CPU_QUOTA_SHARE = 0.5;
/** Default thread count for numeric libraries in a fork's commands. */
export const FORK_THREADS = 4;
/** The slice every fork scope joins, so one quota caps all forks together. */
export const FORK_SLICE = "pi-forks.slice";
const THREAD_VARS = ["OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"];

/** Returns `env` with each numeric library's thread variable set to `threads`, unless already set. */
export function withThreadCaps(env: NodeJS.ProcessEnv, threads: number = FORK_THREADS): NodeJS.ProcessEnv {
	const capped = { ...env };
	for (const name of THREAD_VARS) capped[name] ??= String(threads);
	return capped;
}

/** The systemd `CPUWeight` of `pi.slice`, below the default 100. Only a weight on `pi.slice` ranks forks below the rest of the session, as the scopes and `pi-forks.slice` have no heavier siblings. */
export const FORK_CPU_WEIGHT = 20;

/** Runs `systemctl` with `args` and returns its exit status and error message. */
export type SystemctlRunner = (args: string[]) => { status: number | null; error?: string };

const runSystemctl: SystemctlRunner = (args) => {
	const result = spawnSync("systemctl", args, { stdio: ["ignore", "ignore", "pipe"], encoding: "utf8" });
	return { status: result.status, error: result.error?.message ?? result.stderr?.trim() };
};

/** Starts the fork slice, gives it a total CPU quota and its parent a low CPU weight, for this boot only. Logs once on failure. */
export function setUpForkSlice(quota: string, run: SystemctlRunner = runSystemctl, log: (line: string) => void = console.warn): void {
	const parent = FORK_SLICE.replace(/-[^-]*\.slice$/, ".slice");
	const steps = [
		["--user", "start", FORK_SLICE],
		["--user", "set-property", "--runtime", FORK_SLICE, `CPUQuota=${quota}`],
		["--user", "set-property", "--runtime", parent, `CPUWeight=${FORK_CPU_WEIGHT}`],
	];
	for (const args of steps) {
		const { status, error } = run(args);
		if (status === 0) continue;
		log(`pi-context: could not set up ${FORK_SLICE} (${args.slice(1, 3).join(" ")}): ${error ?? `exit ${status}`}`);
		return;
	}
}

export interface ForkLimits {
	/** A systemd `MemoryMax` value, such as `16G`. */
	memoryMax?: string;
	/** A systemd `CPUQuota` value, such as `400%`. */
	cpuQuota?: string;
	/** A systemd `CPUQuota` value for all forks together, such as `1600%`. */
	totalCpuQuota?: string;
}

/** Whether `systemd-run --user --scope` can start a process here. */
export const systemdScopeWorks = (): boolean => spawnSync("systemd-run", ["--user", "--scope", "--quiet", "true"], { stdio: "ignore" }).status === 0;

export interface CappedCommand {
	command: string[];
	/** Stops the whole scope, with any process left in it, once. Resolves at once where the command is not capped. */
	release: () => Promise<void>;
}

/** Runs `systemctl` with `args` and resolves with its exit status and stderr. */
export type SystemctlLauncher = (args: string[]) => Promise<{ status: number | null; stderr: string }>;

const launchSystemctl: SystemctlLauncher = (args) =>
	new Promise((resolve) => {
		const child = spawn("systemctl", args, { stdio: ["ignore", "ignore", "pipe"], detached: true });
		let stderr = "";
		child.stderr.on("data", (chunk) => (stderr += chunk));
		child.on("error", (error) => resolve({ status: null, stderr: error.message }));
		child.on("close", (status) => resolve({ status, stderr }));
		child.unref();
	});

const UNIT_GONE = /not loaded|not found|does not exist/i;

/** Stops a scope's unit, warning on any failure except that the unit is already gone. */
export async function stopUnit(unit: string, launch: SystemctlLauncher = launchSystemctl, log: (line: string) => void = console.warn): Promise<void> {
	const { status, stderr } = await launch(["--user", "stop", `${unit}.scope`]);
	if (status !== 0 && !UNIT_GONE.test(stderr)) log(`pi-context: could not stop ${unit}: ${stderr.trim()}`);
}

/** Returns a function that wraps a command in a named, capped scope, or leaves it as is where `probe` finds no scope support, and says so once. */
export function forkCapper(probe: () => boolean = systemdScopeWorks, log: (line: string) => void = console.warn, launch: SystemctlLauncher = launchSystemctl, platform: NodeJS.Platform = process.platform, prepareSlice: (quota: string) => void = () => undefined) {
	let sliceQuota: string | undefined;
	let supported: boolean | undefined = platform === "linux" ? undefined : false;
	return (command: string[], { memoryMax = `${Math.floor(os.totalmem() * MEMORY_MAX_SHARE)}`, cpuQuota = `${Math.floor(os.availableParallelism() * CPU_QUOTA_SHARE * 100)}%`, totalCpuQuota = `${Math.floor(os.cpus().length * TOTAL_CPU_QUOTA_SHARE * 100)}%` }: ForkLimits = {}): CappedCommand => {
		if (supported === undefined) {
			supported = probe();
			if (!supported) log("pi-context: systemd-run --user --scope is unavailable, so forks start without a memory or CPU cap");
		}
		if (!supported) return { command, release: async () => undefined };
		if (sliceQuota !== totalCpuQuota) {
			sliceQuota = totalCpuQuota;
			prepareSlice(totalCpuQuota);
		}
		const unit = `pi-fork-${randomUUID()}`;
		let stopping: Promise<void> | undefined;
		return {
			command: ["systemd-run", "--user", "--scope", "--quiet", `--unit=${unit}`, `--slice=${FORK_SLICE}`, "-p", `MemoryMax=${memoryMax}`, "-p", "OOMPolicy=continue", "-p", `CPUQuota=${cpuQuota}`, ...command],
			release: () => (stopping ??= stopUnit(unit, launch, log)),
		};
	};
}

export const capCommand = forkCapper(systemdScopeWorks, console.warn, launchSystemctl, process.platform, setUpForkSlice);
