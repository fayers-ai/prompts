import { createHash, randomUUID } from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { type ExtensionContext, getAgentDir, loadProjectContextFiles } from "@earendil-works/pi-coding-agent";
import { LEAD_PREFIX_FILE, type MainDescription, STUB_PREFIX_FILE } from "../bridge.ts";
import { mainCheckout } from "../git/checkout.ts";
import { COLD_CARD, delegateRulesFile, readHandshake, type Role, ROLES } from "../roles.ts";
import { sessionFileOf } from "../registry.ts";
import type { UiAnswer, UiRequest } from "../runner.ts";
import { type ForkInfo, retainSession } from "../usage-sessions.ts";
import { stateDir } from "../state/dir.ts";
import { skillPrompt } from "./cold/skills.ts";
import { FINISHED_MARK, STUB_SUFFIX } from "./settings.ts";
import { readText } from "./report.ts";

export async function keepSession(files: string, cold: boolean, name: string, runId: string, agentDir = getAgentDir(), info?: ForkInfo): Promise<void> {
	const session = sessionFileOf(files, cold);
	if (!session) return;
	const handshake = readHandshake(path.join(files, "handshake.json"));
	if (!cold && handshake?.inherited === undefined) throw new Error("Cannot retain a warm session without its inherited boundary");
	await retainSession(session, `${name}-${runId}.jsonl`, (cold ? handshake?.billedFrom : handshake?.inherited) ?? undefined, agentDir, info);
}

/** How long a finished fork's files stay, so its session and cost can still be read. */
export const KEEP_FINISHED_MS = 24 * 60 * 60_000;

/** Removes the files of forks that finished more than `KEEP_FINISHED_MS` ago. */
export function sweepFinished(root = stateDir(), now = Date.now()): void {
	if (!fs.existsSync(root)) return;
	for (const dir of fs.readdirSync(root)) {
		const mark = path.join(root, dir, FINISHED_MARK);
		const stat = fs.statSync(mark, { throwIfNoEntry: false });
		if (stat && now - stat.mtimeMs > KEEP_FINISHED_MS) fs.rmSync(path.join(root, dir), { recursive: true, force: true });
	}
	const stubs = path.join(root, STUBS);
	for (const entry of fs.existsSync(stubs) ? fs.readdirSync(stubs) : []) if (now - fs.statSync(path.join(stubs, entry)).mtimeMs > KEEP_FINISHED_MS) fs.rmSync(path.join(stubs, entry), { recursive: true, force: true });
}

export const stubTask = (shared: string) => `${shared}\n\n${STUB_SUFFIX}`;
export const COLD_STUB_TEXT = "You hold the system prompt, rules and context that the cold workers on your model share.";

const STUBS = "stubs";
export const stubsDir = () => stateDir(undefined, STUBS);
/** Names the published stub a child copies, which no `from` can name. */
export const STUB_SOURCE = Symbol("stubSource");
/** Marks the run that builds a stub, which no public fork control reaches, with the pool of the cold worker that asked for it, which the build takes a slot of. */
export const STUB_BUILD = Symbol("stubBuild");
/** The agent type a cold worker started as, which the run records for the views. */
export const AGENT_TYPE = Symbol("agentType");
export const agentOf = (params: object): string | undefined => (params as { [AGENT_TYPE]?: string })[AGENT_TYPE];

/** The files a cold worker of `role` in `dir` reads into its prompt: the context files pi loads for `dir`, with the agent dir's AGENTS.md replaced by its delegate rules as the worker does, and the SYSTEM.md and APPEND_SYSTEM.md files. */
function promptInputs(role: Role, dir: string): [string, string | undefined][] {
	const agentDir = getAgentDir();
	const rules = path.resolve(agentDir, "AGENTS.md");
	const rulesFile = delegateRulesFile(role.name, agentDir);
	const delegateRules = rulesFile && readText(rulesFile);
	const context = loadProjectContextFiles({ cwd: dir, agentDir }).map(({ path: file, content }): [string, string | undefined] => [file, path.resolve(file) === rules ? (delegateRules ?? content) : content]);
	const system = ["SYSTEM.md", "APPEND_SYSTEM.md"].flatMap((name) => [path.join(dir, ".pi", name), path.join(agentDir, name)]).map((file): [string, string | undefined] => [file, readText(file)]);
	return [...context, ...system];
}

/** The role a stub is built as: a team's own, else a reader's with the role's skills, so readers and writers of one agent type share one stub. */
export const stubRole = (role: Role): Role => (role.name === "team" ? role : { ...ROLES.reader, skills: role.skills });

/** The hash that names the stub for a cold worker: it changes with the model and effort, stub role, skills, main checkout of the directory and the prompt files loaded there, by path inside the directory, so a changed prompt builds a new stub. */
export const coldStubHash = (role: Role, model: string, dir: string, mcp: MainDescription): string =>
	createHash("sha256").update(JSON.stringify([model, role.name, COLD_CARD, role.skills, mainCheckout(dir) ?? dir, promptInputs(role, dir).map(([file, text]) => [file.startsWith(dir + path.sep) ? path.relative(dir, file) : file, text]), skillPrompt(role, dir), mcp.tools.map(({ name }) => name), mcp.section])).digest("hex").slice(0, 16);

/** The files that hold the system prompt and tools a copied session must keep sending. */
export const PREFIX_FILES = [LEAD_PREFIX_FILE, STUB_PREFIX_FILE];

/** Copies what a child needs of the stub run's files to `dir` in one rename, so no reader sees half a stub. */
export function publishStub(files: string, dir: string): void {
	const temp = `${dir}.${randomUUID()}.tmp`;
	fs.mkdirSync(temp, { recursive: true });
	fs.cpSync(path.join(files, "session"), path.join(temp, "session"), { recursive: true });
	for (const name of ["handshake.json", ...PREFIX_FILES]) if (fs.existsSync(path.join(files, name))) fs.copyFileSync(path.join(files, name), path.join(temp, name));
	try {
		fs.renameSync(temp, dir);
	} catch (error) {
		fs.rmSync(temp, { recursive: true, force: true });
		if (!fs.existsSync(dir)) throw error;
	}
}

export const jsonl = (records: unknown[]) => records.map((record) => `${JSON.stringify(record)}\n`).join("");

export function relayDialog(name: string, ctx: ExtensionContext) {
	return async (request: UiRequest): Promise<UiAnswer | undefined> => {
		if (!ctx.hasUI) return undefined;
		const title = `[fork ${name}] ${request.title}`;
		if (request.method === "confirm") return { confirmed: await ctx.ui.confirm(title, String(request.message ?? "")) };
		if (request.method === "select") return { value: await ctx.ui.select(title, request.options as string[]) };
		if (request.method === "input") return { value: await ctx.ui.input(title, request.placeholder as string | undefined) };
		return undefined;
	};
}

/** The session that answers the delegate's permission asks: main, which a team passes on to its members. */
export const permissionParent = (ctx: ExtensionContext) => (process.env.PI_CONTEXT_CHILD && process.env.PI_SUBAGENT_PARENT_SESSION) || ctx.sessionManager.getSessionId();

