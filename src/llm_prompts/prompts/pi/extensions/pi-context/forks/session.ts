import { randomUUID } from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import type { ExtensionContext, ExtensionToolContext } from "@earendil-works/pi-coding-agent";
import { TEAM_LIMIT_ERROR } from "./slots.ts";
import { isTeam, type Role } from "../roles.ts";
import { FINISHED, isLive, membersOf, type Registry, type Run, sessionFileOf } from "../registry.ts";
import { stateDir } from "../state/dir.ts";
import { assertWorkAsk } from "./ask.ts";
import { workKeyHint } from "./steer/work-hint.ts";
import { maxLive } from "./settings.ts";
import { PREFIX_FILES } from "./stub.ts";
import { readText } from "./report.ts";
import { checkoutOf } from "./dir/checkout.ts";
import { hasRetry } from "./retry.ts";
import { createWorktree, restoreWorktree, workspaceProvider } from "../merge.ts";

export const worktreesRoot = () => stateDir(undefined, "worktrees");

/** Throws when a delegate starts a team, so a team's members cannot fork, or when the cap leaves a team no slot for a member. */
export function assertMayStart(role: Role) {
	if (role.name === "team" && process.env.PI_CONTEXT_CHILD) throw new Error("A team cannot start a team.");
	if (role.name === "team" && maxLive() < 2) throw new Error(TEAM_LIMIT_ERROR);
}

/** The directory a fork of this session works in by default: a team's own worktree, which a warm team's process does not start in. */
export const homeOf = (ctx: Pick<ExtensionContext, "cwd">) => (isTeam() && process.env.PI_CONTEXT_WORKTREE) || ctx.cwd;

/** Throws when a team's writer without its own branch would work outside the team's worktree. */
export function assertInside(base: string, dir: string) {
	const relative = path.relative(fs.realpathSync(base), fs.realpathSync(dir));
	if (relative.startsWith("..") || path.isAbsolute(relative)) throw new Error(`a team's writer may work outside the team's worktree ${base} only with branch, which it pushes, not in ${dir}`);
}

/** Throws in a delegate that is not a team, so a team's members cannot fork. */
export function assertMayFork(ctx?: ExtensionToolContext, work?: string) {
	if (process.env.PI_CONTEXT_CHILD && !isTeam()) throw new Error("Only the top-level session or a team can fork."); else if (ctx) assertWorkAsk(ctx, work);
}

export const sameDir = (a: string, b: string) => fs.realpathSync(a) === fs.realpathSync(b);

/** Whether a finished run's session is still there to continue with a new task. */
export const canContinue = (run: Run): boolean => !run.stub && [...FINISHED, "cancelled"].includes(run.state) && Boolean(run.files && sessionFileOf(run.files, Boolean(run.model)));

/** The latest finished run named `name` whose session is still there. */
/** `runs` and the members of their teams, which their team wrote to its run dir. */
export const withMembers = (runs: Run[]): Run[] => [...runs, ...runs.flatMap((run) => (run.role === "team" && run.files ? membersOf(run.files) : [])).filter((member) => !runs.some((run) => run.id === member.id))];

/** The live member of a team in `runs` named `name`, with its team, which only the team can steer. */
export const liveMember = (runs: Run[], name: string): { member: Run; team: Run } | undefined => {
	for (const team of runs) {
		const member = team.role === "team" && team.files ? membersOf(team.files).find((candidate) => candidate.name === name && isLive(candidate)) : undefined;
		if (member) return { member, team };
	}
};

/** The run `fork_steer` reaches by `name`: its first live fork, else its newest finished one it can continue. */
export const steerTarget = (registry: Registry, name: string): Run | undefined => registry.live().find((run) => !run.stub && run.name === name) ?? withMembers(registry.all()).filter((run) => run.name === name && canContinue(run)).at(-1);

/** Throws when `run` failed before it started, so it has no session for fork_resume or `from` to continue. */
export function assertStarted(run: Run | undefined) {
	if (run?.state === "failed" && !canContinue(run)) throw new Error(`fork ${run.name} failed before it started, so it has no session to continue: call fork again with its task, or fork_resume ${run.name} with no task to retry it as the same fork call`);
}

export function finishedRun(runs: Run[], name: string): Run & { files: string } {
	const finished = runs.filter(canContinue);
	const run = finished.filter((candidate) => candidate.name === name).at(-1);
	if (!run?.files) assertStarted(runs.filter((candidate) => !candidate.stub && candidate.name === name).at(-1));
	if (!run?.files && hasRetry(name)) throw new Error(`fork ${name} failed before it started, so it has no session to continue: call fork again with its task, or fork_resume ${name} with no task to retry it as the same fork call`);
	if (!run?.files) throw new Error(`no finished fork ${name}. Finished: ${finished.map((candidate) => candidate.name).join(", ") || "none"}${workKeyHint(runs, name)}`);
	return { ...run, files: run.files };
}

/** Copies the session of the finished run in `source` into the new run directory `files`, for a child to continue: a warm seed or a cold worker's newest session, under a new header id with the source as its parent, with the source's handshake and lead prefix. The last copied entry becomes the warm handshake's `inherited` or the cold one's `billedFrom`, so the child is billed only for its own turns, and a cold copy sends its source's prompt cache key. */
export function copySession(source: string, files: string, cold: boolean): void {
	const session = sessionFileOf(source, cold);
	if (!session) throw new Error(`the session in ${source} is gone`);
	const copy = cold ? path.join(files, "session", path.basename(session)) : path.join(files, "seed.jsonl");
	fs.mkdirSync(path.dirname(copy), { recursive: true, mode: 0o700 });
	const [header, ...rest] = fs.readFileSync(session, "utf8").split("\n").filter(Boolean);
	const parent = JSON.parse(header);
	const inherited = rest.length ? (JSON.parse(rest.at(-1)!).id as string) : null;
	const forked = { ...parent.piContextFork, parentSessionId: parent.id, ...(!cold && { inherited }) };
	fs.writeFileSync(copy, `${[JSON.stringify({ ...parent, id: randomUUID(), piContextFork: forked }), ...rest].join("\n")}\n`, { mode: 0o600 });
	const handshake = readText(path.join(source, "handshake.json"));
	const sourceHandshake = handshake ? JSON.parse(handshake) : undefined;
	const boundary = cold ? { billedFrom: inherited, cacheKey: sourceHandshake?.cacheKey ?? parent.id } : { inherited };
	if (sourceHandshake) fs.writeFileSync(path.join(files, "handshake.json"), JSON.stringify({ ...sourceHandshake, ...boundary }), { mode: 0o600 });
	for (const name of PREFIX_FILES) if (fs.existsSync(path.join(source, name))) fs.copyFileSync(path.join(source, name), path.join(files, name));
}

/** Points the session's header at `cwd`, where the child continues it: pi refuses a session whose stored directory is gone, such as a stub's removed worktree. */
export function rehomeSession(session: string, cwd: string): void {
	const [header, ...rest] = fs.readFileSync(session, "utf8").split("\n").filter(Boolean);
	fs.writeFileSync(session, `${[JSON.stringify({ ...JSON.parse(header), cwd }), ...rest].join("\n")}\n`, { mode: 0o600 });
}

type Tree = NonNullable<Run["tree"]>;

/** The worktree a resumed run works in: its kept one, or a new one for a writer that started without it (a summary fork that was lost before its worktree existed). None for a writer that works in place in a worktree it was given. */
export async function resumeTree(registry: Registry, run: Run, writes: boolean, dir: string, root: string): Promise<Tree | undefined> {
	if (run.tree) {
		await restoreWorktree(run.tree, root);
		return run.tree;
	}
	if (run.worktree && fs.existsSync(run.worktree)) return undefined;
	const checkout = writes ? await checkoutOf(path.resolve(dir), true) : undefined;
	const tree = checkout ? await createWorktree(checkout, root, run.name, run.own) : undefined;
	if (tree) registry.update(run.id, { worktree: tree.path, branch: tree.branch, tree });
	return tree;
}

/** The workspace provider's worktree a writer run continues in: the one the run already has, else a new one where the provider claims `dir`. Given a registry, it records the worktree on the run. */
export async function providerWorkspace(registry: Registry | undefined, run: Run, writes: boolean, dir: string): Promise<{ path: string; created: boolean } | undefined> {
	if (!writes) return undefined;
	const provider = workspaceProvider();
	const kept = !run.tree && run.worktree && fs.existsSync(run.worktree) ? run.worktree : undefined;
	const found = kept ? { path: kept, created: false } : provider && (await provider.claims(dir)) ? { path: (await provider.create(dir, run.name)).path, created: true } : undefined;
	if (found) registry?.update(run.id, { worktree: found.path });
	return found;
}
