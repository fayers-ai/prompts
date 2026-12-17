// Adds /restart and the restart tool, which quit pi and start it again on the same session in the same Herdr pane. In herdr-core it keeps the terminal and types the resume command into its shell. Elsewhere it prints the `pi` command that resumes the session.
// Commands: /restart
// Env: HERDR_ENV, HERDR_PANE_ID, HERDR_BIN_PATH (set by Herdr), HC_TERMINAL_ID (set by herdr-core), PI_CONTEXT_CHILD (set in a delegate, which cannot restart)
import { execFileSync, spawn, spawnSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { CONFIG_DIR_NAME, type ExtensionAPI, type ExtensionContext, getAgentDir, parseArgs, type SessionManager } from "@earendil-works/pi-coding-agent";
import { Type } from "typebox";
import { forkRegistry } from "../pi-context/registry.ts";
import { markRestart } from "../pi-context/start-reason.ts";
import { tempRoot } from "../pi-context/tmp/scratch.ts";

export const CONTINUE_MESSAGE = "Restart finished. Continue the task. If nothing is open, end the turn with no reply text.";
const MANAGED_MESSAGE = "A delegate cannot restart pi. Report the change to your lead instead.";
const PASSED_ENV = /^(PATH|HERDR_.*)$/;
const START_ATTEMPTS = 30;
const EXIT_WAIT_TICKS = 600;
const GONE_WAIT_TICKS = 50;
const NAME_LENGTH = 32;

const quote = (value: string): string => `'${value.replaceAll("'", "'\\''")}'`;

export interface RestartPlan {
	pid: number;
	log: string;
	pane: string;
	name: string;
	args: string[];
	herdr: string;
}

// Shell script that waits up to 120s for pi to exit and for Herdr to see the pane's agent gone, starts pi with args
// in the pane, then tells it to continue. Herdr frees the name and sees the shell prompt only a moment later, so the start is
// retried. A busy pane means a start already launched pi there, so the script goes on to the prompt.
export function restartScript({ pid, log, pane, name, args, herdr }: RestartPlan): string {
	const bin = quote(herdr);
	return (
		`exec >>${quote(log)} 2>&1; w=0; while kill -0 ${pid} 2>/dev/null; do w=$((w+1)); [ $w -ge ${EXIT_WAIT_TICKS} ] && exit 1; sleep 0.2; done; ` +
		`w=0; while ${bin} agent get ${quote(pane)} >/dev/null 2>&1 && [ $w -lt ${GONE_WAIT_TICKS} ]; do w=$((w+1)); sleep 0.2; done; n=0; ` +
		`until out=$(${bin} agent start ${quote(name)} --kind pi --pane ${quote(pane)} -- ${args.map(quote).join(" ")} 2>&1); do ` +
		`echo "$out"; case "$out" in *agent_pane_busy*) break;; esac; n=$((n+1)); [ $n -ge ${START_ATTEMPTS} ] && exit 1; sleep 1; done; ` +
		`${bin} agent prompt ${quote(pane)} ${quote(CONTINUE_MESSAGE)}`
	);
}

export interface HcRestartPlan {
	pid: number;
	log: string;
	terminal: string;
	args: string[];
	hc: string;
}

// herdr-core variant. The terminal is kept, so it gets a shell when pi quits. The script waits for pi to exit, then types the
// resume command into that shell, retrying until the terminal accepts it.
export function hcRestartScript({ pid, log, terminal, args, hc }: HcRestartPlan): string {
	const bin = quote(hc);
	const line = `pi ${[...args, CONTINUE_MESSAGE].map(quote).join(" ")}`;
	return (
		`exec >>${quote(log)} 2>&1; w=0; while kill -0 ${pid} 2>/dev/null; do w=$((w+1)); [ $w -ge ${EXIT_WAIT_TICKS} ] && exit 1; sleep 0.2; done; sleep 1; n=0; ` +
		`until ${bin} send ${quote(terminal)} ${quote(line)}; do n=$((n+1)); [ $n -ge ${START_ATTEMPTS} ] && exit 1; sleep 1; done; ${bin} keep ${quote(terminal)} --off`
	);
}

// argv that runs the script in a transient user unit, with the env a unit does not inherit.
export function systemdArgv(script: string, systemdRun: string, env: NodeJS.ProcessEnv): string[] {
	const passed = Object.entries(env).filter(([name, value]) => PASSED_ENV.test(name) && value !== undefined);
	return [systemdRun, "--user", "--collect", "--quiet", ...passed.map(([name, value]) => `--setenv=${name}=${value}`), "--", "sh", "-c", script];
}

// A valid Herdr agent name ([a-z][a-z0-9_-]{0,31}) derived from the pane id, unique because pane ids are.
export const paneAgentName = (pane: string): string => `pi-${pane.toLowerCase().replace(/[^a-z0-9_-]/g, "-")}`.slice(0, NAME_LENGTH);

// The args of pi's own resume command (OSC 7577): the agent and session dirs where not the default, the session, and the
// restriction and resource flags pi started with.
function resumeArgs(ctx: ExtensionContext): string[] {
	const agentDir = path.resolve(getAgentDir());
	const sessionDir = (ctx.sessionManager as SessionManager).getCustomSessionDir();
	return [
		...(agentDir === path.join(os.homedir(), CONFIG_DIR_NAME, "agent") ? [] : ["--agent-dir", agentDir]),
		...(sessionDir ? ["--session-dir", sessionDir] : []),
		"--session",
		ctx.sessionManager.getSessionFile()!,
		...parseArgs(process.argv.slice(2)).resumeFlags,
	];
}

// Returns the Herdr agent name of the pane, or one derived from the pane id where it has none.
function agentName(herdr: string, pane: string): string {
	try {
		const name = JSON.parse(execFileSync(herdr, ["agent", "get", pane], { encoding: "utf8", timeout: 5000 })).result?.agent?.name;
		if (name) return name;
	} catch {}
	return paneAgentName(pane);
}

function onPath(command: string): string | undefined {
	for (const dir of (process.env.PATH ?? "").split(path.delimiter)) {
		const candidate = path.join(dir, command);
		try {
			fs.accessSync(candidate, fs.constants.X_OK);
			return candidate;
		} catch {}
	}
	return undefined;
}

// Starts the script outside pi's process tree. Returns whether it started.
function launch(script: string): boolean {
	const systemdRun = onPath("systemd-run");
	if (systemdRun) {
		const [command, ...args] = systemdArgv(script, systemdRun, process.env);
		if (spawnSync(command, args, { stdio: "ignore", timeout: 10_000 }).status === 0) return true;
	}
	try {
		const child = spawn("sh", ["-c", script], { detached: true, stdio: "ignore" });
		child.on("error", () => {});
		child.unref();
		return child.pid !== undefined;
	} catch {
		return false;
	}
}

// Returns the reason pi cannot restart now, or undefined where it can.
function blocker(ctx: ExtensionContext): string | undefined {
	if (process.env.PI_CONTEXT_CHILD) return MANAGED_MESSAGE;
	if (!ctx.sessionManager.getSessionFile()) return "The session is not saved, so it cannot be resumed after a restart.";
	return undefined;
}

// Starts the restart helper for this pane or terminal. Returns whether it started.
function startRestart(ctx: ExtensionContext): boolean {
	const args = resumeArgs(ctx);
	const herdr = process.env.HERDR_BIN_PATH || onPath("herdr");
	const pane = process.env.HERDR_PANE_ID;
	const manual = `Quit pi, then run: pi ${args.map(quote).join(" ")}`;
	const terminal = process.env.HC_TERMINAL_ID;
	const hc = onPath("hc");
	const hcMode = process.env.HERDR_ENV !== "1" && !!terminal && !!hc;
	const fail = (text: string, level: "info" | "error") => {
		ctx.ui.notify(text, level);
		return false;
	};
	if (!hcMode && (process.env.HERDR_ENV !== "1" || !herdr || !pane)) return fail(`Not in a Herdr pane or herdr-core terminal, so pi cannot restart itself. ${manual}`, "info");
	if (hcMode && spawnSync(hc!, ["keep", terminal!], { stdio: "ignore", timeout: 10_000 }).status !== 0) return fail(`Could not keep the herdr-core terminal alive across the restart. ${manual}`, "error");
	const log = path.join(fs.mkdtempSync(path.join(tempRoot(process.env), "pi-restart-")), "restart.log");
	const script = hcMode
		? hcRestartScript({ pid: process.pid, log, terminal: terminal!, args, hc: hc! })
		: restartScript({ pid: process.pid, log, pane: pane!, name: agentName(herdr!, pane!), args, herdr: herdr! });
	return launch(script) || fail(`Could not start the restart helper. ${manual}`, "error");
}

export default function (pi: ExtensionAPI) {
	let requested = false, warnedForks = "";

	pi.on("agent_settled", (event) => {
		const wanted = requested;
		requested = false;
		if (!wanted || event.aborted) return;
		pi.sendUserMessage("/restart", { expandPromptTemplates: true });
	});

	pi.registerTool({
		name: "restart",
		label: "Restart pi",
		description:
			"Quit pi after this turn and start it again on this session in the same Herdr pane or herdr-core terminal, to load a new pi version or extensions that /reload cannot. Call it alone, as your last action.",
		promptSnippet: "Restart pi on this session after this turn",
		parameters: Type.Object({}),
		async execute(_toolCallId, _params, _signal, _onUpdate, ctx) {
			const blocked = blocker(ctx);
			if (blocked) throw new Error(blocked);
			const forks = (forkRegistry()?.live() ?? []).map((run) => run.name).join(", ");
			if (forks && forks !== warnedForks) {
				warnedForks = forks;
				throw new Error(`background forks ${forks} are still running. A restart ends them, and each one resumes after it from its kept session and worktree. Call restart again to restart anyway.`);
			}
			warnedForks = "";
			requested = true;
			return { content: [{ type: "text", text: "Restart requested. Pi restarts after this turn, then sends a message to continue." }], details: {}, terminate: true };
		},
	});

	pi.registerCommand("restart", {
		description: "Quit pi and start it again on this session in the same Herdr pane or herdr-core terminal",
		handler: async (_args, ctx) => {
			if (!ctx.isIdle()) {
				requested = true;
				return;
			}
			const blocked = blocker(ctx);
			if (blocked) {
				ctx.ui.notify(blocked, "error");
				return;
			}
			if (!startRestart(ctx)) return;
			markRestart(ctx.sessionManager.getSessionFile?.());
			ctx.shutdown();
		},
	});
}
