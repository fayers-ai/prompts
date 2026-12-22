// Defines the roles of delegated pi sessions, the tool_call guard that enforces them, and the rule set a cold worker loads.
import { latestOf } from "./branch.ts";
import fs from "node:fs";
import { installedSetting } from "./installed.ts";
import os from "node:os";
import path from "node:path";
import { getAgentDir, type ExtensionAPI, type ExtensionContext, type ToolCallEvent } from "@earendil-works/pi-coding-agent";
import { globRegExp, isReadOnlyTool } from "../read-mcp/index.ts";
import { RUNNER } from "../llm-prompts/test-output-fold.ts";
import { shellWrites } from "./guard/shell-writes.ts";
import { symlinkEscapes } from "./guard/symlinks.ts";
import { pushBranchBlock } from "./guard/push-branch.ts";
import { toolCacheRoots } from "./guard/tool-caches.ts";
import { coverTracker } from "./guard/cover.ts";
import { inputStrings, onlyRuns, pathWords, QUOTED, resultRefs, words } from "./guard/inline.ts";
import { growthTracker, nestedCallsOf, type Entry } from "./pace/growth.ts";
import { mainCheckout } from "./git/checkout.ts";
import { delegateSkills } from "./forks/cold/skills.ts";
import { stateDir } from "./state/dir.ts";
import { tempRoots } from "./tmp/scratch.ts";

export type Role = {
	name: "reader" | "writer" | "team" | "orchestrator";
	/** What the role does, without the opening and the closing a card adds. */
	duty: string;
	card: string;
	/** Allowed non-MCP tool names, as globs. */
	tools: string[];
	/** Allowed MCP tool names (`mcp__<server>__<tool>`), as globs. */
	mcp: string[];
	readMcp?: ReadMcp[];
	skills: string[];
	/** The role writes in its own worktree. */
	writes: boolean;
};

export type Block = { block: true; reason: string };

export type ReadMcp = { tool: string; argsMatch?: Record<string, string> };

const WARM_OPENING = "You are a fork. Do not call fork.";
const COLD_OPENING = "You are a delegate given one self-contained task, so do not call fork. Checkpoint rewind each detour (a test run, a debug loop, a large log or diff) once acted on. End with a `reply` call: your outcome, ref and report, and in `asks` any question only the user can answer, never asked directly.";
const OUTCOME = "Rewind each finished detour. End with `reply`: outcome, ref, report, and user-only questions in `asks`.";
const READ_TOOLS = ["checkpoint", "read", "grep", "find", "bash", "codemode", "web_search", "fetch_content", "get_search_content", "result_fetch", "transcript", "reply", "compact_now", "consult", "sleep", "work"];
const FORK_TOOLS = ["fork", "fork_resume", "fork_cancel", "fork_steer", "fork_list"];
const ASK_TOOLS = ["ask_user", "asks"];
/** Tools that refuse to run in a delegate, so a role's glob never grants them. */
const MAIN_ONLY_TOOLS = ["restart", "reload_now", "change_dir"];
/** Every tool main has but the fork, ask and main-only tools. */
const WRITER_TOOLS = [...READ_TOOLS, "edit", "write", "process", "*"];
const MEMORY_MCP = ["mcp__memory__read_*", "mcp__memory__search_*", "mcp__memory__get_*", "mcp__memory__list_*", "mcp__memory__add_observations", "mcp__memory__vote"];
const READ_MCP = ["mcp__semble__*", ...MEMORY_MCP];
const ALL_MCP = ["mcp__*", ...MEMORY_MCP];

/** A role's duty, and its card for a warm fork. */
const cards = (duty: string) => ({ duty, card: `${WARM_OPENING} ${duty} ${OUTCOME}` });

/** Whether this session is a team coordinator, which forks members and waits for them. */
export const isTeam = (): boolean => process.env.PI_CONTEXT_ROLE === "team";

export const ROLES: Record<Exclude<Role["name"], "orchestrator">, Role> = {
	reader: {
		name: "reader",
		...cards("You are read-only. Investigate and report. Do not change files or git state. Memory: append only."),
		tools: READ_TOOLS,
		mcp: READ_MCP,
		skills: [],
		writes: false,
	},
	writer: {
		name: "writer",
		...cards("You work in your own git worktree. Commit your work there. Do not touch other paths. Memory: append only."),
		tools: WRITER_TOOLS,
		mcp: ALL_MCP,
		skills: [],
		writes: true,
	},
	team: {
		name: "team",
		...cards("You are the team coordinator that was asked for, so do not fork a team. Fork each member with the fork tool as a reader or writer, and give each branch its own writer. Do not edit files yourself: fork a worker writer for each edit. Tell each review member to run the pr-review skill and write its receipts. You work in your own git worktree, and your writers' commits land there. A writer given branch, and optionally base and target (another checkout), instead starts on that new branch and lands by pushing it. After you fork them, end your turn without polling or sleeping: each result arrives as a message when its member finishes. Then put any ask of theirs in the asks of your own reply, and report once."),
		tools: [...WRITER_TOOLS, ...FORK_TOOLS],
		mcp: ALL_MCP,
		skills: [],
		writes: true,
	},
};

/** The top-level session under `--orchestrate`: it delegates the work and reads only rules, skills and its handoff. */
const ORCHESTRATOR: Role = {
	name: "orchestrator",
	duty: "",
	card: "",
	tools: [...FORK_TOOLS, "asks", "ask_user", "checkpoint", "result_fetch", "transcript", "compact_now", "reload_now", "codemode", "sleep", "read"],
	mcp: ["mcp__memory__*"],
	skills: [],
	writes: false,
};

/** The system prompt card of a cold worker of any role. Its first message names its role. */
export const COLD_CARD = COLD_OPENING;

/** The role whose tools a cold worker declares: a team its own, a reader or writer the writer's, so both send one prompt prefix. Its own role still limits what it may call. */
export const declaredRole = (role: Role): Role => (role.name === "team" ? role : ROLES.writer);

const matches = (globs: string[], name: string) => globs.some((glob) => globRegExp(glob).test(name));

const MCP_RESOURCE_TOOLS = new Set(["list_mcp_resources", "list_mcp_resource_templates", "read_mcp_resource"]);
/** Whether a delegate's call of the tool runs in main, over the bridge. */
export const isProxied = (name: string) => name.startsWith("mcp__") || MCP_RESOURCE_TOOLS.has(name);

const FORWARDED = Symbol.for("llm-prompts.pi-context.forwarded");
/** Counts of the pending one-shot tokens of a delegate's MCP calls that main runs for it, by `forwardKey`. */
const forwarded = (): Map<string, number> => ((globalThis as any)[FORWARDED] ??= new Map());
const forwardKey = (parentId: string, tool: string, args: unknown) => JSON.stringify([parentId, tool, args ?? {}]);

/** Runs `call`, a delegate's MCP call that main runs as a nested call of its tool call `parentId`, with a one-shot token that lets that call alone past the orchestrate guard. */
export async function forwardCall<T>(parentId: string, tool: string, args: unknown, call: () => Promise<T>): Promise<T> {
	const key = forwardKey(parentId, tool, args);
	const tokens = forwarded();
	tokens.set(key, (tokens.get(key) ?? 0) + 1);
	try {
		return await call();
	} finally {
		takeToken(key);
	}
}

/** Whether a delegate's MCP call that main runs for it, as a nested call of `parentId`, holds a token. */
export const isForwarded = (parentId: string, tool: string, args: unknown) => (forwarded().get(forwardKey(parentId, tool, args)) ?? 0) > 0;

/** Uses up one token of `key`, and returns whether there was one. */
function takeToken(key: string): boolean {
	const tokens = forwarded();
	const count = tokens.get(key) ?? 0;
	if (count > 1) tokens.set(key, count - 1);
	else tokens.delete(key);
	return count > 0;
}

const WRITE_TOOLS = ["edit", "write"];
const SHELL_TOOLS = ["bash", "process"];
const PATH_KEYS = ["path", "file_path"];
const PATH_ARGS = [...PATH_KEYS, "cwd"];
const startsProcess = (toolName: string, input: Record<string, unknown>) => toolName === "process" && input.action === "start";
const SERVER = /\b(dev|serve|server|start|watch|preview)\b/;

const inside = (root: string, target: string) => target === root || target.startsWith(root + path.sep);
const realOr = (target: string) => {
	try { return fs.realpathSync(target); } catch { return target; }
};
/** The path a write to `target` lands on: each existing symlink in it followed, dangling ones too. */
const canonical = (target: string, depth = 0): string => {
	if (fs.existsSync(target)) return realOr(target);
	if (depth < 40 && fs.lstatSync(target, { throwIfNoEntry: false })?.isSymbolicLink()) return canonical(path.resolve(path.dirname(target), fs.readlinkSync(target)), depth + 1);
	const parent = path.dirname(target);
	return parent === target ? target : path.join(canonical(parent, depth), path.basename(target));
};
const escapeRegExp = (text: string) => text.replace(/[.+?^${}()|[\]\\]/g, "\\$&");

/** Every absolute spelling of `target`: itself, its real path, and each of those through the home directory's real path or symlink. */
function aliasesOf(target: string): string[] {
	const homes = [...new Set([os.homedir(), realOr(os.homedir())])];
	const known = [...new Set([target, realOr(target)])];
	return [...new Set(known.flatMap((alias) => [alias, ...homes.filter((home) => inside(home, alias)).flatMap((from) => homes.map((to) => to + alias.slice(from.length)))]))];
}

/** The ways a shell command can name `dir`: its aliases, and the aliases under the home directory spelled `~`, `$HOME` and `${HOME}`. */
const shellSpellings = (dir: string) => aliasesOf(dir).flatMap((alias) => [alias, ...(inside(os.homedir(), alias) ? ["~", "$HOME", "${HOME}"].map((home) => home + alias.slice(os.homedir().length)) : [])]);

export const expandHome = (target: string) => (target === "~" || target.startsWith("~/") ? path.join(os.homedir(), target.slice(1)) : target);

/** Matches any shell spelling of the given directories as a whole path or path prefix. */
const shellPathPattern = (dirs: string[]) => new RegExp(`(?<![\\w.~/$])(?:${dirs.flatMap(shellSpellings).sort((a, b) => b.length - a.length).map(escapeRegExp).join("|")})(?![\\w.-])`, "g");

/** Whether the shell command names `repo` other than as part of `worktree` or as an `ln` target. */
function namesMainCheckout(command: string, worktree: string, repo: string): boolean {
	const worktreePath = shellPathPattern([worktree]);
	const inWorktree = (offset: number) => [...command.matchAll(worktreePath)].some((match) => match.index === offset);
	return [...command.matchAll(shellPathPattern([repo]))].some(({ index, 0: spelling }) => !inWorktree(index) && !isLinkTarget(command, index, spelling.length));
}

/** Returns a block when the role may not make this call. A role with `writes` may write only inside its worktree and the temp dir, and may not name its main checkout `repo` in a shell command. */
/** Whether `role` may use the tool at all, before any check of its input. A glob never grants a fork, ask or main-only tool, which a role must name. `readMcp` never grants a memory tool outside `MEMORY_MCP`. */
export const mayUse = (role: Role, toolName: string): boolean => toolName.startsWith("mcp__") ? mayUseMcpByGlob(role, toolName) || (matches((role.readMcp ?? []).map(({ tool }) => tool), toolName) && (serverOf(toolName) !== serverOf(MEMORY_MCP[0]) || matches(MEMORY_MCP, toolName))) : role.tools.includes(toolName) || (matches(role.tools, toolName) && ![...FORK_TOOLS, ...ASK_TOOLS, ...MAIN_ONLY_TOOLS].includes(toolName));

const toolOf = (name: string) => name.split("__").slice(2).join("__");
/** Whether a glob of `role.mcp` allows the tool. Globs that name the tool's server replace the rest for it. A role without `writes` never gets a tool with "write" in its name this way. */
const mayUseMcpByGlob = (role: Role, toolName: string) => matches(globsFor(role.mcp, toolName), toolName) && (role.writes || !/write/i.test(toolOf(toolName)));
const globsFor = (globs: string[], name: string) => (globs.some((glob) => serverOf(glob) === serverOf(name)) ? globs.filter((glob) => serverOf(glob) === serverOf(name)) : globs);

export const withReadMcp = (role: Role, readMcp: ReadMcp[] = []): Role => ({ ...role, readMcp });

const serverOf = (name: string) => name.split("__")[1] ?? "";

/** The `readMcp` entries for read-only tools of MCP servers that no MCP glob of `role` names, other than tools a `readMcp` entry of `role` names: those without "write" in their name whose `readOnlyHint` is true or, without one, whose name reads as read-only. */
export function readOnlyMcp(role: Role, tools: { name: string; annotations?: { readOnlyHint?: boolean } }[]): ReadMcp[] {
	const servers = role.mcp.map(serverOf);
	const named = (role.readMcp ?? []).map(({ tool }) => tool);
	return tools
		.filter(({ name, annotations }) => isReadOnlyTool(name, annotations) && !servers.some((server) => globRegExp(server).test(serverOf(name))) && !matches(named, name))
		.map(({ name }) => ({ tool: name }));
}

const anchored = (pattern: string) => new RegExp(`^(?:${pattern})(?![\\s\\S])`);
const argsMatch = ({ argsMatch = {} }: ReadMcp, input: Record<string, unknown>) => Object.entries(argsMatch).every(([key, pattern]) => typeof input[key] === "string" && anchored(pattern).test(input[key]));

const compiles = (pattern: unknown) => {
	try {
		return typeof pattern === "string" && Boolean(anchored(pattern));
	} catch {
		return false;
	}
};
const isReadMcp = (entry: unknown): entry is ReadMcp => {
	const { tool, argsMatch } = (entry ?? {}) as { tool?: unknown; argsMatch?: unknown };
	return typeof tool === "string" && (argsMatch === undefined || (typeof argsMatch === "object" && argsMatch !== null && !Array.isArray(argsMatch) && Object.values(argsMatch).every(compiles)));
};

export function checkReadMcp(value: unknown): { valid: ReadMcp[]; dropped: unknown[] } {
	if (value === undefined) return { valid: [], dropped: [] };
	if (!Array.isArray(value)) return { valid: [], dropped: [value] };
	return { valid: value.filter(isReadMcp), dropped: value.filter((entry) => !isReadMcp(entry)) };
}

/** The note a reader's block gets when a writer may make the call: its lead can upgrade it on the same session. */
export const UPGRADE_HINT = 'If the task needs this call, reply blocked so your lead can make you a writer with fork_resume({name, task, role: "writer"}).';

export function decide(role: Role, toolName: string, input: Record<string, unknown>, worktree?: string, repo?: string, agentDir = getAgentDir()): Block | undefined {
	const hint = role.name === "reader" && mayUse(ROLES.writer, toolName) ? ` ${UPGRADE_HINT}` : "";
	if (!mayUse(role, toolName)) return { block: true, reason: `role ${role.name} may not use ${toolName}${hint}` };
	if (toolName.startsWith("mcp__") && !mayUseMcpByGlob(role, toolName) && !role.readMcp?.some((entry) => globRegExp(entry.tool).test(toolName) && argsMatch(entry, input))) {
		return { block: true, reason: `role ${role.name} may call ${toolName} only with arguments the llmPrompts.forks.readMcp setting allows${hint}` };
	}
	if (startsProcess(toolName, input) && typeof input.command === "string" && (RUNNER.test(input.command) || !SERVER.test(input.command))) return { block: true, reason: `role ${role.name} may start only a server with process start, because a fork ends when its turn ends and its processes stop with it. Run it in the foreground with bash and a timeout instead` };
	if (!role.writes) return undefined;
	if (worktree && repo && SHELL_TOOLS.includes(toolName) && typeof input.command === "string" && namesMainCheckout(input.command, worktree, repo)) {
		return { block: true, reason: `role ${role.name} may not name the main checkout ${repo} in a command, even to read it. Use your worktree ${worktree} instead` };
	}
	if (worktree && SHELL_TOOLS.includes(toolName) && typeof input.command === "string") {
		const cwd = typeof input.cwd === "string" ? path.resolve(worktree, expandHome(input.cwd)) : worktree;
		const blocked = (shellWrites(input.command, cwd) ?? []).map((target) => writeBlock(role, target, worktree, repo, agentDir, [...tempRoots(), "/dev", ...toolCacheRoots()])).find(Boolean);
		if (blocked) return blocked;
		const pushReason = pushBranchBlock(input.command, worktree);
		if (pushReason) return { block: true, reason: pushReason };
		const linkOut = symlinkEscapes(input.command, cwd, worktree)[0];
		if (linkOut) return { block: true, reason: `role ${role.name} may not link to ${linkOut}, which is not inside ${worktree}. A symlink out of the worktree lets a later install write through it` };
	}
	if (SHELL_TOOLS.includes(toolName) && typeof input.command === "string" && GIT_STASH.test(input.command.replace(QUOTED, "''"))) return { block: true, reason: `role ${role.name} may not run git stash, because every worktree of the repo shares one stash list. Make a WIP commit or use git diff > file instead` };
	if (!(WRITE_TOOLS.includes(toolName) || startsProcess(toolName, input))) return undefined;
	if (!worktree) return { block: true, reason: `role ${role.name} has no worktree to write in` };
	const target = PATH_ARGS.map((key) => input[key]).find((value) => typeof value === "string");
	return writeBlock(role, typeof target === "string" ? path.resolve(worktree, expandHome(target)) : undefined, worktree, repo, agentDir, tempRoots());
}

/** The block for a write to `resolved`, which may land only inside `worktree`, a fork worktree of another repo under the agent dir, or one of `extraRoots`. */
function writeBlock(role: Role, lexical: string | undefined, worktree: string, repo: string | undefined, agentDir: string, extraRoots: string[] = []): Block | undefined {
	const resolved = lexical && canonical(lexical);
	if (resolved && [worktree, stateDir(agentDir, "worktrees"), ...extraRoots].flatMap(aliasesOf).some((root) => inside(root, resolved))) return undefined;
	const main = resolved && repo ? aliasesOf(repo).find((root) => inside(root, resolved)) : undefined;
	if (main !== undefined && resolved) return { block: true, reason: `role ${role.name} may not change the main checkout ${repo}. Use ${worktree + resolved.slice(main.length)} in your worktree instead` };
	if (resolved && aliasesOf(agentDir).some((root) => inside(root, resolved))) return { block: true, reason: installedReason(role, agentDir, worktree) };
	return { block: true, reason: `role ${role.name} may write only inside ${worktree} or the temp dir ${os.tmpdir()}. Work in another repo needs a new writer fork with that repo as target: reply blocked and the lead starts it` };
}

const installedReason = (role: Role, agentDir: string, worktree: string) => `role ${role.name} may not change installed prompt files under ${agentDir}. Edit the source in ${worktree}/src/llm_prompts/prompts/ instead`;

const GIT_STASH = /(?:^|[;&|\n(]\s*)(?:\w+=\S*\s+|env\s+(?:-\S+\s+)*)*git(?:\s+(?:-[cC]\s+\S+|-\S+))*\s+stash\b(?!\s+(?:list|show)\b)/;
const shellQuote = (text: string) => `'${text.replaceAll("'", "'\\''")}'`;
const SEPARATOR = /[;&|\n]/;

/** Whether the text at `offset` is an operand of an `ln` command other than its last, which names what the link points at, not a path it writes. */
function isLinkTarget(command: string, offset: number, length: number): boolean {
	const start = Math.max(...[";", "&", "|", "\n"].map((separator) => command.lastIndexOf(separator, offset - 1))) + 1;
	const rest = command.slice(offset + length).replace(/^\S*/, "");
	const end = rest.search(SEPARATOR);
	return /^\s*ln\s/.test(command.slice(start, offset)) && /\S/.test(end === -1 ? rest : rest.slice(0, end));
}

/** Points main-directory paths in the call at the worktree, in place. Bash and started processes also run in the worktree. */
export function rewriteForWorktree(toolName: string, input: Record<string, unknown>, worktree: string, mainCwd: string): void {
	if ((toolName === "bash" || toolName === "process") && typeof input.command === "string") {
		const command = input.command.replace(shellPathPattern([worktree, mainCwd]), (spelling, offset: number, whole: string) => (aliasesOf(worktree).includes(spelling) || isLinkTarget(whole, offset, spelling.length) ? spelling : worktree));
		const prefix = `cd ${shellQuote(worktree)} && `;
		input.command = toolName === "process" || command.startsWith(prefix) ? command : prefix + command;
	}
	if (toolName === "bash") return;
	for (const key of PATH_ARGS) {
		const value = typeof input[key] === "string" ? expandHome(input[key]) : undefined;
		if (value === undefined || aliasesOf(worktree).some((root) => inside(root, value))) continue;
		const main = aliasesOf(mainCwd).find((root) => inside(root, value));
		input[key] = main === undefined ? path.resolve(worktree, value) : worktree + value.slice(main.length);
	}
	if (startsProcess(toolName, input) && !(typeof input.cwd === "string" && aliasesOf(worktree).some((root) => inside(root, input.cwd as string)))) input.cwd = worktree;
}

const optionalString = (value: unknown) => (typeof value === "string" ? value : undefined);

/** Reads a delegate's handshake. `inherited` is the last entry a warm fork copied from main's session. A cold worker continuing a copied session has `billedFrom`, the last copied entry, and `cacheKey`, its source's prompt cache key. */
export function readHandshake(file: string): { role: Role; worktree?: string; repo?: string; inherited?: string | null; billedFrom?: string | null; cacheKey?: string; readMcp: ReadMcp[]; model?: string; thinking?: string; section?: string; stub?: boolean } | undefined {
	try {
		const { role, worktree, repo, inherited, billedFrom, cacheKey, readMcp, model, thinking, section, stub } = JSON.parse(fs.readFileSync(file, "utf8")) as { role?: string; worktree?: unknown; repo?: unknown; inherited?: unknown; billedFrom?: unknown; cacheKey?: unknown; readMcp?: unknown; model?: unknown; thinking?: unknown; section?: unknown; stub?: unknown };
		if (role === undefined || !Object.hasOwn(ROLES, role)) return undefined;
		return { role: ROLES[role as keyof typeof ROLES], worktree: optionalString(worktree), repo: optionalString(repo), inherited: inherited === null ? null : optionalString(inherited), billedFrom: billedFrom === null ? null : optionalString(billedFrom), cacheKey: optionalString(cacheKey), readMcp: checkReadMcp(readMcp).valid, model: optionalString(model), thinking: optionalString(thinking), section: optionalString(section), stub: stub === true };
	} catch {
		return undefined;
	}
}

/** Builds the tool_call handler of a delegated session from its handshake file. A bad handshake blocks every call. */
export function childGuard(handshakeFile: string): (event: ToolCallEvent, ctx: ExtensionContext) => Block | undefined {
	const child = readHandshake(handshakeFile);
	return ({ toolName, input }, { cwd }) => {
		if (!child) return { block: true, reason: `pi-context handshake ${handshakeFile} is unreadable or names an unknown role` };
		const worktree = child.role.writes ? child.worktree : undefined;
		if (worktree) rewriteForWorktree(toolName, input, worktree, cwd);
		return decide(withReadMcp(child.role, child.readMcp), toolName, input, worktree, child.repo);
	};
}

/** Under the `orchestrate` flag, blocks every tool call of the top-level session that the orchestrator role may not make, and every read of a file `mayReadDoc` does not allow. */
export function registerOrchestrator(pi: ExtensionAPI, agentDir = getAgentDir()): void {
	const mayRead = docReader(pi, agentDir);
	pi.on("tool_call", ({ toolName, parentToolCallId, input }, { cwd }) => {
		if (pi.getFlag("orchestrate") !== true) return undefined;
		// The bridge already checked a delegate's forwarded MCP call against the delegate's role.
		if (parentToolCallId !== undefined && isProxied(toolName) && takeToken(forwardKey(parentToolCallId, toolName, input))) return undefined;
		const extra = (pi.getSettings?.() as { llmPrompts?: { orchestrate?: { mcp?: unknown } } } | undefined)?.llmPrompts?.orchestrate?.mcp;
		const mcp = Array.isArray(extra) ? extra.filter((glob): glob is string => typeof glob === "string") : [];
		const block = decide({ ...ORCHESTRATOR, mcp: [...ORCHESTRATOR.mcp, ...mcp] }, toolName, input);
		if (block || toolName !== "read") return block;
		const target = (input as { path?: unknown }).path;
		if (typeof target === "string" && mayRead(target, cwd)) return undefined;
		return { block: true, reason: `role orchestrator may read only ${path.join(agentDir, "AGENTS.md")}, the Markdown files of its rules and skills, the loaded skills and HANDOFF.md` };
	});
}

const INLINE_WORK_TOOLS = ["bash", "read", "grep", "find", "ls", "web_search", "fetch_content", "get_search_content", "result_fetch", "transcript", "mcp__*"];
const INLINE_RESET_TOOLS = ["fork", "fork_resume", "fork_steer", "ask_user"];
const INLINE_EXEMPT_COMMANDS = ["git push", "gh pr", "fai-prompts contribute"];
const INLINE_EXEMPT_MCP = ["mcp__memory__*"];
type InlineGuardSettings = { tokens?: unknown; limit?: unknown; commands?: unknown; mcp?: unknown };
const stringsOr = (value: unknown, fallback: string[]) => (Array.isArray(value) ? value.filter((item): item is string => typeof item === "string") : fallback);

/** A successful result of a reset tool that covers the inline work, of a codemode script that called one, or of a checkpoint rewind. */
const resetsInlineWork = (uncovering: Set<string>) => ({ message }: Entry) =>
	message?.role === "toolResult" &&
	!message.isError &&
	((INLINE_RESET_TOOLS.includes(message.toolName ?? "") && !uncovering.has(message.toolCallId ?? "")) ||
		nestedCallsOf(message).some((call) => INLINE_RESET_TOOLS.includes(call.name) && !uncovering.has(call.id ?? "")) ||
		(message.toolName === "checkpoint" && message.details?.action === "rewind"));

/**
 * In a top-level session with the fork tool active, blocks a work call once context grew by `llmPrompts.inlineGuard.tokens` tokens since the last ask_user result, or fork, fork_resume or fork_steer result whose call names a target of the inline work, or successful checkpoint rewind, across user messages and reloads.
 * A codemode script's first counted call decides for all its counted calls, and its later blocked calls get a short reason. A delegate's MCP call that main runs for it is not blocked.
 * Exempt: shell commands of `commands`, with file writes before them, MCP tools of `mcp`, a result_fetch of a fork report, and a read of a file that a user message or tool result named by path since then, or that `mayReadDoc` allows.
 * Also exempt since then: a non-shell call whose input strings, other than `action`, a user message or an earlier allowed call named, and a result_fetch of a ref a tool result named.
 */
export function registerInlineGuard(pi: ExtensionAPI, agentDir = getAgentDir()): void {
	const mayRead = docReader(pi, agentDir);
	const uncovering = coverTracker(pi, (toolName) => matches(INLINE_WORK_TOOLS, toolName));
	const growth = growthTracker(pi, resetsInlineWork(uncovering));
	const named = new Set<string>();
	const targets = new Set<string>();
	let anchor: string | undefined;
	let warned = false;
	const learn = (text: string, names: string[] = []) => {
		for (const word of pathWords(text)) named.add(word);
		for (const name of names) targets.add(name);
	};
	pi.on("input", ({ text, source }) => void (source !== "extension" && learn(text, words(text))));
	const scripts = new Map<string, boolean | undefined>();
	pi.on("tool_result", ({ toolName, toolCallId, parentToolCallId, content }) => {
		for (const part of content ?? []) if (part.type === "text") learn(part.text, resultRefs(part.text));
		if (toolName === "codemode" && parentToolCallId === undefined) scripts.delete(toolCallId);
	});
	pi.on("tool_call", ({ toolName, toolCallId, parentToolCallId, input }, ctx) => {
		const scripted = parentToolCallId !== undefined && scripts.has(parentToolCallId) && !(isProxied(toolName) && isForwarded(parentToolCallId, toolName, input));
		if (parentToolCallId !== undefined && !scripted) return undefined;
		if (toolName === "codemode") return void scripts.set(toolCallId, undefined);
		if (pi.getFlag("orchestrate") === true || !matches(INLINE_WORK_TOOLS, toolName) || !pi.getActiveTools().includes("fork")) return undefined;
		const measure = growth(ctx);
		if (measure.anchor !== anchor) for (const set of [named, targets]) set.clear();
		anchor = measure.anchor;
		const settings = ((pi.getSettings?.() as { llmPrompts?: { inlineGuard?: InlineGuardSettings } } | undefined)?.llmPrompts?.inlineGuard ?? {}) as InlineGuardSettings;
		if (settings.limit !== undefined && !warned) {
			warned = true;
			ctx.ui.notify("llmPrompts.inlineGuard.limit is ignored: set llmPrompts.inlineGuard.tokens instead.", "warning");
		}
		if (toolName === "bash" && typeof input.command === "string" && onlyRuns(input.command, stringsOr(settings.commands, INLINE_EXEMPT_COMMANDS))) return undefined;
		if (toolName.startsWith("mcp__") && matches(stringsOr(settings.mcp, INLINE_EXEMPT_MCP), toolName)) return undefined;
		if (toolName === "result_fetch" && /^rc-fork-/.test(String(input.ref))) return undefined;
		const values = toolName === "bash" ? [] : inputStrings(input);
		if (values.length && values.every((value) => targets.has(value))) return undefined;
		const target = (input as { path?: unknown }).path;
		if (toolName === "read" && typeof target === "string" && target && (mayRead(target, ctx.cwd) || [...named].some((word) => samePath(word, target, ctx.cwd)))) return undefined;
		const verdict = scripts.get(parentToolCallId ?? "");
		const blocked = verdict ?? measure.tokens >= (typeof settings.tokens === "number" ? settings.tokens : installedSetting("nudgeTokens"));
		if (parentToolCallId) scripts.set(parentToolCallId, blocked);
		if (blocked) return { block: true, reason: verdict ? "Not run: the inline-work guard blocked this codemode script. checkpoint rewind the finished work, then rerun the script, or fork one reader for it." : `~${Math.round(measure.tokens / 1000)}K tokens of context grew inline since the last fork or checkpoint rewind. Nothing in this call ran. checkpoint rewind the finished work, then retry this call, or fork one reader for the next lookup. A mark does not reset this.` };
		for (const value of values) targets.add(value);
		return undefined;
	});
}

const samePath = (word: string, target: string, cwd: string) => path.resolve(cwd, expandHome(word)) === path.resolve(cwd, expandHome(target.replace(/^@/, "")));

/** Tracks the loaded skills and returns whether `mayReadDoc` allows a read of `target` from `cwd`, counting HANDOFF.md in `cwd` and the loaded skill files. */
function docReader(pi: ExtensionAPI, agentDir: string): (target: string, cwd: string) => boolean {
	let skillFiles: string[] = [];
	pi.on("before_agent_start", ({ systemPromptOptions: { skills } }) => void (skillFiles = skills.map(({ filePath }) => filePath)));
	return (target, cwd) => mayReadDoc(realOr(path.resolve(cwd, expandHome(target))), realOr(cwd), path.resolve(agentDir), [path.join(cwd, "HANDOFF.md"), ...skillFiles]);
}

/** Whether `real` is the agent dir's AGENTS.md or one of `files`, or a Markdown file inside the agent dir's real skills or rules directory when that directory does not hold `realCwd`. */
function mayReadDoc(real: string, realCwd: string, agentDir: string, files: string[]): boolean {
	if ([path.join(agentDir, "AGENTS.md"), ...files].some((file) => realOr(file) === real)) return true;
	return real.endsWith(".md") && ["skills", "rules"].map((dir) => realOr(path.join(agentDir, dir))).some((root) => !inside(root, realCwd) && inside(root, real));
}

/** The file a writer's first message reads its writer-only rules from. */
export const WRITER_RULES = "AGENTS.writer.md";

/** The rules file a cold worker of `role` loads in place of AGENTS.md: AGENTS.reader.md, without the main-session-only and writer-only rules, for a reader or writer where it exists, else AGENTS.delegate.md, without the main-session-only rules. */
export const delegateRulesFile = (role: Role["name"], agentDir = getAgentDir()): string | undefined =>
	[...(role === "team" ? [] : ["AGENTS.reader.md"]), "AGENTS.delegate.md"].map((name) => path.resolve(agentDir, name)).find((candidate) => fs.existsSync(candidate));

const CHECKOUT_PATHS = "checkout-paths";

/** Puts the agent dir's `delegateRulesFile` in place of its AGENTS.md, keeps only the `delegateSkills`, and names each context file inside a linked worktree `cwd` by its path in the main checkout, as a worker there sends, telling the agent again where its latest note names other paths, such as one a copied stub carries, or none apply. */
export function registerDelegateRules(pi: ExtensionAPI, role: Role["name"], agentDir = getAgentDir(), cwd = process.cwd()): void {
	const checkout = mainCheckout(cwd);
	const rules = path.resolve(agentDir, "AGENTS.md");
	const delegateRules = delegateRulesFile(role, agentDir);
	pi.on("before_agent_start", ({ systemPromptOptions: { contextFiles, skills = [] } }, ctx) => {
		skills.splice(0, skills.length, ...delegateSkills(skills));
		const file = contextFiles.find((candidate) => path.resolve(candidate.path) === rules);
		if (file && delegateRules) file.content = fs.readFileSync(delegateRules, "utf8");
		const renamed = checkout ? contextFiles.filter((context) => inside(cwd, path.resolve(context.path))) : [];
		if (checkout) for (const context of renamed) context.path = path.join(checkout, path.relative(cwd, path.resolve(context.path)));
		const content = renamed.length ? `Use each context file your system prompt names under ${checkout} at the same path under ${cwd}.` : "Use each context file at the path your system prompt names.";
		const latest = latestOf(ctx.sessionManager, (entry) => entry.type === "compaction" || (entry.type === "custom_message" && entry.customType === CHECKOUT_PATHS));
		if (latest?.type === "custom_message" ? latest.content === content : !renamed.length) return undefined;
		return { message: { customType: CHECKOUT_PATHS, content, display: false } };
	});
}
