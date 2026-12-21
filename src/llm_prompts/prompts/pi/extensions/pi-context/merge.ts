// Creates a git worktree for a writer delegate, or takes one from a worktree provider another extension registers, and lands its commits on the main checkout, one landing at a time: check the commits, then fast-forward.
// Config: llmPrompts.forks.privateNames in pi settings (regex of private names that must not land, besides the home directory path)
// Env: LLM_PROMPTS_CONTRIBUTE_RECORD (the contribute record file, else contribute-worktrees.json in llm-prompts' data folder under LLM_PROMPTS_HOME or XDG_DATA_HOME)
import { execFile } from "node:child_process";
import { createHash } from "node:crypto";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { withFetchLock } from "../core/git/fetch-lock.js";
import { makeLanding, PUSH_REMOTE, upstreamOf, type LandOptions, type Landing, type Ran, type Worktree } from "../core/landing.js";
import { errorMessage } from "../core/value/index.js";
import { inUse, ownerOf } from "./forks/kept/held.ts";
import { describeUnlanded } from "./git/unlanded.ts";
import { refreshOwnCheckout } from "./git/fresh-checkout.ts";
import { installedSetting, installedValue } from "./installed.ts";
import { expandHome } from "./roles.ts";

export type { Event, Landing, LandOptions, Worktree } from "../core/landing.js";
export { PUSH_REMOTE };

/** Output ceiling for child processes whose output can exceed the 1 MiB Node default. */
export const EXEC_MAX_BUFFER_BYTES = 64 * 1024 * 1024;

const run = (command: string, args: string[], cwd: string, signal?: AbortSignal, env?: NodeJS.ProcessEnv) =>
	new Promise<Ran>((resolve) => {
		execFile(command, args, { cwd, signal, env, maxBuffer: EXEC_MAX_BUFFER_BYTES }, (error, stdout, stderr) => {
			const code = error ? (typeof error.code === "number" ? error.code : 1) : 0;
			resolve({ code, out: stdout + stderr + (error && typeof error.code !== "number" ? error.message : "") });
		});
	});

/** Runs git, with each fetch under the repository's fetch lock. */
const lockedGit = withFetchLock((cwd, args, signal) => run("git", args, cwd, signal), (cwd, argv, signal) => run(argv[0], argv.slice(1), cwd, signal));
const git = (cwd: string, ...args: string[]) => lockedGit(cwd, args);
const real = (file: string): string => {
	try {
		return fs.realpathSync(file);
	} catch {
		return path.resolve(file);
	}
};
const CONFIG_LOCKED = /could not lock config file/;
const CONFIG_TRIES = 5;
const CONFIG_DELAY_MS = 100;

/** Runs a git command that writes `.git/config`, retrying with a doubling delay while another process holds the config lock. */
async function gitConfig(cwd: string, ...args: string[]): Promise<Ran> {
	let ran = await git(cwd, ...args);
	for (let n = 1, delay = CONFIG_DELAY_MS; n < CONFIG_TRIES && ran.code && CONFIG_LOCKED.test(ran.out); n++, delay *= 2) {
		await new Promise((resolve) => setTimeout(resolve, delay));
		ran = await git(cwd, ...args);
	}
	return ran;
}

/** `gitConfig`, failing with the git output on a nonzero exit. */
async function gitConfigOut(cwd: string, ...args: string[]): Promise<void> {
	const { code, out } = await gitConfig(cwd, ...args);
	if (code) throw new Error(`git ${args.join(" ")} failed: ${out.trim()}`);
}

const upstream = (repo: string) => upstreamOf((cwd, args) => git(cwd, ...args), repo);

/** A short key naming a repository by its directory name and path. */
export const repoKey = (repo: string) => `${path.basename(repo)}-${createHash("sha1").update(repo).digest("hex").slice(0, 8)}`;

/** Makes a writer's worktree in place of a git worktree, registered on `globalThis[WORKTREE_PROVIDER]`. */
export interface WorktreeProvider {
	/** Makes a git checkout of `target` on a new branch `branch` from `base`, or returns undefined to leave it to a git worktree. `gitDir` names the checkout when it is a directory inside `path`. */
	create(target: string, branch: string, base: string): Promise<{ path: string; gitDir?: string } | undefined>;
	remove(path: string): Promise<void>;
}

export const WORKTREE_PROVIDER = Symbol.for("pi-context.worktree-provider");

/** Makes the worktree of a writer whose directory is a multi-package workspace root, not a git checkout, registered on `globalThis[WORKSPACE_PROVIDER]`. Nothing lands from it: the writer hands landing back to the lead. */
export interface WorkspaceProvider {
	/** Whether `dir` is a workspace root this provider makes worktrees of. */
	claims(dir: string): Promise<boolean>;
	/** Makes the worktree of the workspace at `dir` for the fork `name`, at a path the provider picks. */
	create(dir: string, name: string): Promise<{ path: string }>;
	remove(path: string): Promise<void>;
}

export const WORKSPACE_PROVIDER = Symbol.for("pi-context.workspace-provider");

export const workspaceProvider = () => (globalThis as { [WORKSPACE_PROVIDER]?: WorkspaceProvider })[WORKSPACE_PROVIDER];

const provider = () => (globalThis as { [WORKTREE_PROVIDER]?: WorktreeProvider })[WORKTREE_PROVIDER];

/** Renames the local branch `branch` to a free `<branch>-backup` or `<branch>-backup-<n>`, which no branch has as its name or ref prefix, with no upstream, and returns the new name. */
async function backUp(repo: string, branch: string): Promise<string> {
	let backup = `${branch}-backup`;
	for (let n = 2; await gitOut(repo, "for-each-ref", "--count=1", `refs/heads/${backup}`); n++) backup = `${branch}-backup-${n}`;
	await gitOut(repo, "branch", "-m", branch, backup);
	await gitConfig(repo, "branch", "--unset-upstream", backup);
	return backup;
}

/** The branch ref that the paused rebase or bisect in the worktree `dir` returns to, if any. */
async function pausedBranch(dir: string): Promise<string | undefined> {
	const { code, out } = await git(dir, "rev-parse", "--absolute-git-dir");
	if (code) return undefined;
	const read = (file: string) => fs.readFileSync(path.join(out.trim(), file), "utf8").trim();
	const paused = ["rebase-merge/head-name", "rebase-apply/head-name", "BISECT_START"].find((file) => fs.existsSync(path.join(out.trim(), file)));
	return paused === "BISECT_START" ? `refs/heads/${read(paused)}` : paused && read(paused);
}

/** Removes the kept fork worktree `dir` under `root` and returns true, never for `repo` itself, when it has no uncommitted changes and no fork or process works in it. The branch and its commits stay. */
async function removeKept(repo: string, dir: string, root: string): Promise<boolean> {
	if (real(dir) === real(repo) || path.relative(fs.realpathSync(root), dir).startsWith("..") || (await git(dir, "status", "--porcelain")).out !== "" || inUse(dir)) return false;
	return (await git(repo, "worktree", "remove", dir)).code === 0;
}

/** Fails, naming the worktree and the fix, when another worktree has the local branch `branch` checked out, or detached by a paused rebase or bisect of it. */
async function refuseHeld(repo: string, branch: string, root?: string): Promise<void> {
	const ref = `refs/heads/${branch}`;
	for (const fields of (await gitOut(repo, "worktree", "list", "--porcelain", "-z")).split("\0\0").map((entry) => entry.split("\0"))) {
		const dir = fields[0].slice("worktree ".length);
		if (!fields.includes(`branch ${ref}`) && !(fields.includes("detached") && (await pausedBranch(dir)) === ref)) continue;
		const kept = root && fields.includes(`branch ${ref}`) && !path.relative(fs.realpathSync(root), dir).startsWith("..");
		if (kept && (await removeKept(repo, dir, root))) continue;
		const owner = ownerOf(dir);
		const dirty = kept && (await git(dir, "status", "--porcelain")).out !== "";
		const self = real(dir) === real(repo);
		const remedy = self ? "pick a new branch name" : owner ? `call fork_resume ${owner} with a task to continue it, or pick a new branch name` : dirty ? "commit or discard the changes there, then remove that worktree, or pick a new branch name" : "remove that worktree, or pick a new branch name";
		throw new Error(`the local branch ${branch} is checked out in ${dir}${dirty ? ", a kept fork worktree with uncommitted changes" : ""}${owner ? `, the worktree of fork ${owner}` : ""}: ${remedy}`);
	}
}

/** Adds a worktree on the branch `branch` from the commit `from`: a new branch, or a kept one that `from` contains, which moves to `from`. A kept branch with commits `from` lacks is renamed by `backUp` first, and its new name returned. Fails first, naming the worktree and the fix, when another worktree has `branch` checked out. A failed add deletes only the branch it made. An own branch gets the push remote branch of the same name as its upstream, so a plain `git push` works. */
async function addBranchWorktree(repo: string, dir: string, branch: string, from: string, own: boolean, root?: string): Promise<string | undefined> {
	await refuseHeld(repo, branch, root);
	const backup = (await hasLocal(repo, branch)) && (await git(repo, "merge-base", "--is-ancestor", `refs/heads/${branch}`, from)).code ? await backUp(repo, branch) : undefined;
	const made = !backup && (await hasLocal(repo, branch)) ? undefined : await git(repo, "branch", "--no-track", branch, from);
	const added = made?.code ? made : await git(repo, "worktree", "add", ...(made ? [dir, branch] : ["-B", branch, dir, from]));
	if (added.code && made?.code === 0) await git(repo, "update-ref", "-d", `refs/heads/${branch}`, `${from}^{commit}`);
	if (added.code) throw new Error(`${added.out.trim()}${backup ? `; the local branch ${branch} is kept as ${backup}` : ""}`);
	if (own) for (const [key, value] of [["remote", PUSH_REMOTE], ["merge", `refs/heads/${branch}`]]) await gitConfigOut(repo, "config", `branch.${branch}.${key}`, value);
	return backup;
}

/** The last worktree add queued for each git common directory. Git fails a worktree command that reads the files another `git worktree add` is still writing. */
const worktreeAdds = new Map<string, Promise<unknown>>();

/** Runs `add` once the worktree adds queued before it for the repository at `repo` end. */
async function oneAtATime<T>(repo: string, add: () => Promise<T>): Promise<T> {
	const common = await gitOut(repo, "rev-parse", "--path-format=absolute", "--git-common-dir");
	const added = (worktreeAdds.get(common) ?? Promise.resolve()).then(add, add);
	worktreeAdds.set(common, added.catch(() => undefined));
	return added;
}

/** `dirs/name`, or `dirs/<name>-<n>` when that directory exists. */
function freeDir(dirs: string, name: string): string {
	for (let n = 1; ; n++) {
		const dir = path.join(dirs, n === 1 ? name : `${name}-${n}`);
		if (!fs.existsSync(dir)) return dir;
	}
}

/** `name`, or `<name>-<n>` when a kept fork already holds the branch `fork/<name>`, which every worktree of the repository shares, or the directory under `dirs`. A left branch with no directory and nothing unmerged is deleted and its name reused. */
async function freeForkName(repo: string, dirs: string, name: string): Promise<string> {
	for (let n = 1; ; n++) {
		const free = n === 1 ? name : `${name}-${n}`;
		if (fs.existsSync(path.join(dirs, free))) continue;
		const branch = `fork/${free}`;
		if (!(await hasLocal(repo, branch)) || (!(await unmerged(repo, branch, "HEAD")) && (await git(repo, "branch", "-D", branch)).code === 0)) return free;
	}
}

/** The trailer `fai-prompts contribute sync` puts on each copy of a worktree branch it adds to main. */
const COPY_TRAILER = "Contribute-Copy";

/** The file where `fai-prompts contribute` records its worktree branches. */
const contributeRecord = () =>
	process.env.LLM_PROMPTS_CONTRIBUTE_RECORD ||
	path.join(process.env.LLM_PROMPTS_HOME ? path.join(expandHome(process.env.LLM_PROMPTS_HOME), "llm-prompts", "data") : path.join(process.env.XDG_DATA_HOME || path.join(os.homedir(), ".local", "share"), "llm-prompts"), "contribute-worktrees.json");

/** The author time and subject of the first commit of each branch the contribute record says it copied into `repo`'s main. None when the record cannot be read. */
function recordedCopies(repo: string): Set<string> {
	try {
		const root = fs.realpathSync(repo);
		const { entries } = JSON.parse(fs.readFileSync(contributeRecord(), "utf8")) as { entries: { repo?: string; copied?: string | null }[] };
		return new Set(entries.filter((entry) => entry.copied && entry.repo === root).map((entry) => entry.copied as string));
	} catch {
		return new Set();
	}
}

/** Where a plain writer on `base` starts when `base` holds commits the upstream lacks that `COPY_TRAILER` marks, or whose author time and subject the contribute record holds as a copy: `floor`, the commit where `base` left the upstream, and `from`, its other commits replayed on `floor` in order, leaving out those that end up empty. Undefined when there is no such copy or no upstream. `held`, why the copies stay, when one of those commits is a merge, or a replay conflicts or fails. */
async function withoutCopies(repo: string, base: string): Promise<{ floor: string; from: string } | { held: string } | undefined> {
	const up = await upstream(repo);
	const listed = await git(repo, "log", "--reverse", `--format=%H %P%x09%(trailers:key=${COPY_TRAILER},valueonly,separator=%x2C)%x09%at%x09%s`, `${up}..${base}`);
	const recorded = recordedCopies(repo);
	const rows = (listed.code ? [] : listed.out.split("\n").filter(Boolean)).map((row) => {
		const [ids, trailer, ...identity] = row.split("\t");
		return { ids: ids.split(" ").filter(Boolean), copy: Boolean(trailer) || recorded.has(identity.join("\t")) };
	});
	if (!rows.some(({ copy }) => copy)) return undefined;
	if (rows.some(({ ids }) => ids.length > 2)) return { held: `${base} holds a merge commit that ${up} lacks` };
	const floor = await gitOut(repo, "merge-base", base, up);
	let from = floor;
	for (const [sha] of rows.filter(({ copy }) => !copy).map(({ ids }) => ids)) {
		const merged = await git(repo, "merge-tree", "--write-tree", `--merge-base=${sha}^`, from, sha);
		if (merged.code) return { held: `commit ${sha.slice(0, 12)} on ${base} conflicts once the copies are left out` };
		const tree = merged.out.split("\n")[0];
		if (tree === (await gitOut(repo, "rev-parse", `${from}^{tree}`))) continue;
		const [name, email, date, message] = (await gitOut(repo, "log", "-1", "--format=%an%x00%ae%x00%aI%x00%B", sha)).split("\0");
		const made = await run("git", ["commit-tree", tree, "-p", from, "-m", message.trimEnd()], repo, undefined, { ...process.env, GIT_AUTHOR_NAME: name, GIT_AUTHOR_EMAIL: email, GIT_AUTHOR_DATE: date });
		if (made.code) return { held: `could not replay commit ${sha.slice(0, 12)}: ${made.out.trim()}` };
		from = made.out.trim();
	}
	return { floor, from };
}

/** The push remote's tip of the current branch, else of its default branch, or undefined where neither exists: the start of a new own branch, never local commits the remote lacks. */
async function pushedHead(repo: string): Promise<string | undefined> {
	const current = (await git(repo, "symbolic-ref", "-q", "--short", "HEAD")).out.trim();
	for (const ref of [current && `${PUSH_REMOTE}/${current}`, await upstream(repo)]) if (ref && (await git(repo, "rev-parse", "--verify", "--quiet", `${ref}^{commit}`)).code === 0) return ref;
	return undefined;
}

/** Whether `keep` is held neither locally nor on the push remote. A remote that cannot be read counts as holding it, and no remote holds nothing. */
async function keepFree(repo: string, keep: string): Promise<boolean> {
	if (await hasLocal(repo, keep)) return false;
	if ((await git(repo, "rev-parse", "--verify", "--quiet", `refs/remotes/${PUSH_REMOTE}/${keep}`)).code === 0) return false;
	if ((await git(repo, "remote", "get-url", PUSH_REMOTE)).code !== 0) return true;
	const listed = await git(repo, "ls-remote", "--heads", PUSH_REMOTE, keep);
	return listed.code === 0 && !listed.out.trim();
}

/** Makes a worktree on a free `fork/<name>` branch from the branch of the repository at `cwd`: the worktree provider's, or else a git worktree under `root`. With `own`, the worktree is on the branch `own.branch` from the ref `own.base`, or on a kept local branch that `own.base` contains, else after `backUp` renames the kept branch, and lands only by a push of that branch. A base on another remote is fetched from that remote first, and a failed fetch throws. A taken directory gives `<name>-2`. With `keep` free locally and on the push remote, the worktree is on `keep` instead of `fork/<name>`. An `own.base` equal to `own.branch` continues the kept local branch from its tip, and its commits land only once on the push remote, which a failed fetch leaves untrusted. Without `own.base`, a branch that exists on the push remote starts from its remote tip, else a new branch starts from the push remote's tip of the current branch or its default branch, never from local commits the remote lacks. Without `own`, the worktree leaves out the contribute copies on the branch, by `withoutCopies`, or else holds them and says why in `held`. */
export async function createWorktree(cwd: string, root: string, name: string, own?: { base?: string; branch?: string }, keep?: string): Promise<Worktree> {
	if (own?.base && !own.branch) throw new Error("base needs a branch name for the new branch");
	const repo = await gitOut(cwd, "rev-parse", "--show-toplevel");
	if (fs.realpathSync(repo) !== fs.realpathSync(cwd)) throw new Error(`Writers need the repository root as the directory, not ${cwd}.`);
	const { own: ownRepo, note: behind } = await refreshOwnCheckout(repo, (installedValue("ownRepos") as string[] | undefined) ?? [], git);
	const dirs = path.join(root, repoKey(repo));
	const free = own?.branch ? name : await freeForkName(repo, dirs, name);
	const branch = own?.branch ?? (keep && (await keepFree(repo, keep)) ? keep : `fork/${free}`);
	let remoteTip: string | undefined;
	let fetched = false;
	if (own?.branch) {
		await gitOut(repo, "check-ref-format", "--branch", branch);
		fetched = (await git(repo, "fetch", "-q", "--prune", PUSH_REMOTE)).code === 0;
		if ((await git(repo, "rev-parse", "--verify", "--quiet", `refs/remotes/${PUSH_REMOTE}/${branch}`)).code === 0) remoteTip = `${PUSH_REMOTE}/${branch}`;
		const baseRemote = own.base?.replace(/^refs\/remotes\//, "").split("/")[0];
		if (baseRemote && (await git(repo, "rev-parse", "--verify", "--quiet", `refs/heads/${own.base}^{commit}`)).code !== 0 && (await gitOut(repo, "remote")).split("\n").includes(baseRemote)) {
			const base = baseRemote === PUSH_REMOTE ? { code: fetched ? 0 : 1, out: "" } : await git(repo, "fetch", "-q", "--prune", baseRemote);
			if (base.code) throw new Error(`could not fetch ${baseRemote} for the base ${own.base}: ${base.out.trim()}`);
		}
		if (remoteTip && own.base && own.base !== branch) throw new Error(`${branch} already exists on ${PUSH_REMOTE}: leave out base to continue it`);
	}
	if (own?.base && own.base !== branch && (await git(repo, "rev-parse", "--verify", "--quiet", `${own.base}^{commit}`)).code !== 0 && (await git(repo, "rev-parse", "--verify", "--quiet", `refs/remotes/${PUSH_REMOTE}/${own.base}^{commit}`)).code === 0) {
		if (!fetched) throw new Error(`could not fetch ${PUSH_REMOTE} for the base ${own.base}`);
		own = { ...own, base: `${PUSH_REMOTE}/${own.base}` };
	}
	const found = own?.base === branch ? (await git(repo, "rev-parse", "--verify", "--quiet", `refs/heads/${branch}^{commit}`)).out.trim() : undefined;
	const fetchedTip = fetched ? remoteTip : undefined;
	const local = found || undefined;
	if (found === "" && !fetchedTip) throw new Error(`base ${branch} names no local branch ${branch}`);
	const base = local ? (fetchedTip ?? (await upstream(repo))) : ((found === "" ? undefined : own?.base) ?? remoteTip ?? (own?.branch && installedSetting("ownBase") === "pushed" && !ownRepo ? await pushedHead(repo) : undefined) ?? ((await git(repo, "symbolic-ref", "-q", "--short", "HEAD")).out.trim() || (await gitOut(repo, "rev-parse", "HEAD"))));
	const snapshot = await mainSnapshot(repo);
	const copies = own?.branch ? undefined : await withoutCopies(repo, base);
	const left = copies && "from" in copies ? copies : undefined;
	const start = left?.floor ?? (local && !(await existing(repo, base)).length ? undefined : await gitOut(repo, "rev-parse", base));
	const kept = { ...(own?.branch && { own: true }), ...(behind && { behind }), start, ...(left && { replayed: left.from }), ...(copies && "held" in copies && { held: copies.held }) };
	const provided = await provider()?.create(repo, branch, local ?? left?.from ?? base);
	if (provided) return { repo, path: provided.path, checkout: await gitOut(provided.gitDir ?? provided.path, "rev-parse", "--show-toplevel"), provided: true, branch, base, snapshot, ...kept };
	const dir = freeDir(dirs, free);
	return { repo, path: dir, branch, base, snapshot, ...kept, backup: await oneAtATime(repo, () => addBranchWorktree(repo, dir, branch, local ?? left?.from ?? start ?? base, Boolean(own?.branch), root)) };
}

/** Has the worktree provider remove a worktree it made. */
async function removeProvided(dir: string): Promise<Ran> {
	const remover = provider();
	if (!remover) return { code: 1, out: `no worktree provider to remove ${dir}` };
	try {
		await remover.remove(dir);
		return { code: 0, out: "" };
	} catch (error) {
		return { code: 1, out: errorMessage(error) };
	}
}

const steps = makeLanding({ git: lockedGit, exists: async (dir) => fs.existsSync(dir), homedir: os.homedir(), removeProvided });
export const { gitOut, mainSnapshot, refusal, dropIfClean, dropIfLanded } = steps;
const { hasLocal, existing, unmerged, landNow } = steps;

/** Makes the git worktree again on its branch, or on a new branch from its base, when it is gone. A base that no longer resolves gives way to the saved start commit, then to the default branch tip. */
export async function restoreWorktree(tree: Worktree, root?: string): Promise<void> {
	if (fs.existsSync(tree.path)) return;
	if (tree.provided) throw new Error(`the worktree ${tree.path} is gone`);
	await git(tree.repo, "worktree", "prune");
	if (tree.own) await git(tree.repo, "fetch", "-q", "--prune", PUSH_REMOTE);
	const resolves = async (ref: string) => (await git(tree.repo, "rev-parse", "--verify", "--quiet", `refs/remotes/${ref}`)).code === 0;
	const pushedRef = tree.pushedRef && (await resolves(tree.pushedRef)) ? tree.pushedRef : undefined;
	const remote = `refs/remotes/${pushedRef ?? `${PUSH_REMOTE}/${tree.branch}`}`;
	const fromRemote = tree.own && (pushedRef !== undefined || (await resolves(`${PUSH_REMOTE}/${tree.branch}`)));
	await oneAtATime(tree.repo, async () => {
		if (await hasLocal(tree.repo, tree.branch)) {
			await refuseHeld(tree.repo, tree.branch, root);
			await gitOut(tree.repo, "worktree", "add", tree.path, tree.branch);
		}
		else {
			const exists = async (ref: string) => (await git(tree.repo, "rev-parse", "--verify", "--quiet", `${ref}^{commit}`)).code === 0;
			const from = fromRemote ? remote : (await exists(tree.base)) ? tree.base : tree.start && (await exists(tree.start)) ? tree.start : await upstream(tree.repo);
			await addBranchWorktree(tree.repo, tree.path, tree.branch, from, Boolean(tree.own), root);
		}
		if (fromRemote && pushedRef) await gitConfigOut(tree.repo, "config", `branch.${tree.branch}.merge`, `refs/heads/${pushedRef.slice(PUSH_REMOTE.length + 1)}`);
	});
}

/** A new worktree on the existing branch `branch`, for a resumed writer. The old worktree `tree` is dropped first if it exists and is clean or its work already landed. A path that is already gone is skipped. The old branch is left in place. */
export async function moveWorktree(tree: Worktree, root: string, name: string, branch: string): Promise<Worktree> {
	if (fs.existsSync(tree.path) && !(await dropIfClean(tree)) && !(await dropIfLanded(tree))) throw new Error(`worktree ${tree.path} of ${tree.branch} holds work that has not landed${await describeUnlanded((cwd, ...args) => git(cwd, ...args), tree.path, await upstream(tree.repo))}, so it cannot move to ${branch}. Land or push that work first, or start a new fork with branch`);
	return createWorktree(tree.repo, root, name, { branch });
}

/** The worktree a continued run works in: the kept one, or a new one when it is gone. A fork that landed by a push continues from `resumeFromTip`. */
export async function resumeWorktree(tree: Worktree, root: string, name: string): Promise<Worktree> {
	if (!fs.existsSync(tree.repo)) throw new Error(`the repository ${tree.repo} of ${tree.branch} no longer exists`);
	if (tree.own) {
		await restoreWorktree(tree, root);
		return { ...tree, snapshot: await mainSnapshot(tree.repo) };
	}
	if (tree.pushedTip) return resumeFromTip(tree, tree.pushedTip, root, name);
	if (fs.existsSync(tree.path)) return { ...tree, snapshot: await mainSnapshot(tree.repo) };
	if (await hasLocal(tree.repo, tree.branch)) {
		if (await unmerged(tree.repo, tree.branch, "HEAD")) {
			await restoreWorktree(tree, root);
			return { ...tree, snapshot: await mainSnapshot(tree.repo) };
		}
		await gitOut(tree.repo, "branch", "-D", tree.branch);
	}
	return createWorktree(tree.repo, root, name, undefined, tree.branch);
}

/** Continues a fork that landed by a push from `tip`, the push remote tip its landing accepted, or afresh once the upstream holds that work. Its landing removed its worktree and branch, so a path or branch of its name belongs to another fork, and it gets a new name then. */
async function resumeFromTip(tree: Worktree, tip: string, root: string, name: string): Promise<Worktree> {
	const fetch = await git(tree.repo, "fetch", "-q", "--prune", PUSH_REMOTE);
	const has = async () => (await git(tree.repo, "cat-file", "-e", `${tip}^{commit}`)).code === 0;
	if (!(await has())) {
		const direct = await git(tree.repo, "fetch", "-q", PUSH_REMOTE, tip);
		if (!(await has())) throw new Error(`the pushed work of ${tree.branch} at ${tip} is gone from ${PUSH_REMOTE} and this repository${[fetch, direct].filter((ran) => ran.code).map((ran) => ` (${ran.out.trim()})`).join("")}`);
	}
	if ((await git(tree.repo, "merge-base", "--is-ancestor", tip, await upstream(tree.repo))).code === 0) return createWorktree(tree.repo, root, name);
	const free = !fs.existsSync(tree.path) && !(await hasLocal(tree.repo, tree.branch));
	const resumed = free ? tree : await createWorktree(tree.repo, root, name);
	if (free) await addBranchWorktree(tree.repo, tree.path, tree.branch, tip, false);
	else await gitOut(resumed.path, "reset", "-q", "--hard", tip);
	if (await dropIfLanded(resumed)) return createWorktree(tree.repo, root, name);
	return { ...resumed, pushedTip: undefined, snapshot: await mainSnapshot(tree.repo) };
}

/** The working directory of every process, from /proc, else from lsof, or undefined when neither lists them. */
async function processDirs(): Promise<string[] | undefined> {
	if (fs.existsSync("/proc/self/cwd")) return fs.readdirSync("/proc").filter((pid) => /^\d+$/.test(pid)).flatMap((pid) => { try { return [fs.readlinkSync(`/proc/${pid}/cwd`)]; } catch { return []; } });
	const listed = await run("lsof", ["-d", "cwd", "-Fn"], os.homedir());
	const dirs = listed.out.split("\n").filter((line) => line.startsWith("n/")).map((line) => line.slice(1));
	return listed.code && !dirs.length ? undefined : dirs;
}

/** The real path of each entry in each directory under `root`. */
const nestedDirs = (root: string) => fs.readdirSync(root, { withFileTypes: true }).filter((entry) => entry.isDirectory()).flatMap((entry) => fs.readdirSync(path.join(root, entry.name)).map((name) => fs.realpathSync(path.join(root, entry.name, name))));

/** How long after session start the first landed-worktree prune waits, and the idle gap between two worktrees. */
export const PRUNE_DELAY_MS = 60_000;
export const PRUNE_GAP_MS = 250;

/** Removes each git worktree in a repository directory under `root` that `dropIfLanded` finds landed, with its branch, unless a process works inside it, and returns their paths. Only the repository of `only` when given. Checks one worktree at a time with `gapMs` of idle time between them. Fetches each repository once, and skips it when the fetch fails. */
export async function pruneLanded(root: string, only?: string, gapMs = PRUNE_GAP_MS): Promise<string[]> {
	const busy = await processDirs();
	if (!busy || !fs.existsSync(root)) return [];
	const inside = (dir: string) => busy.some((cwd) => cwd === dir || cwd.startsWith(`${dir}${path.sep}`));
	const fetched = new Map<string, boolean>();
	const removed: string[] = [];
	const own = only === undefined ? undefined : await git(only, "rev-parse", "--path-format=absolute", "--git-common-dir");
	if (own?.code) return [];
	const mine = own?.out.trim();
	/** Whether `dir` is a checkout of another repository, judged from its `.git` entry without running git. */
	const foreign = (dir: string) => {
		if (mine === undefined) return false;
		try {
			const entry = path.join(dir, ".git");
			return fs.statSync(entry).isDirectory() ? entry !== mine : !/^gitdir: (.*)$/m.exec(fs.readFileSync(entry, "utf8"))?.[1].startsWith(`${mine}${path.sep}`);
		} catch { return true; }
	};
	for (const dir of nestedDirs(root)) {
		if (foreign(dir)) continue;
		await new Promise((resolve) => setTimeout(resolve, gapMs));
		if (inside(dir) || (await git(dir, "rev-parse", "--show-toplevel")).out.trim() !== dir) continue;
		const [common, branch] = [await git(dir, "rev-parse", "--path-format=absolute", "--git-common-dir"), await git(dir, "symbolic-ref", "-q", "--short", "HEAD")];
		if (common.code || branch.code || (mine !== undefined && common.out.trim() !== mine)) continue;
		const repo = path.dirname(common.out.trim());
		if (!fetched.has(repo)) fetched.set(repo, (await git(repo, "fetch", "-q", "--prune", PUSH_REMOTE)).code === 0);
		if (fetched.get(repo) && (await dropIfLanded({ repo, path: dir, branch: branch.out.trim() }))) removed.push(dir);
	}
	return removed;
}

/** Starts `pruneLanded` for the repository of `cwd` once `PRUNE_DELAY_MS` has passed, without keeping the process alive. */
export function prunePassively(root: string, cwd: string): void {
	setTimeout(() => {
		if (pruning) return;
		pruning = pruneLanded(root, cwd).catch(() => undefined).then(() => { pruning = undefined; });
	}, PRUNE_DELAY_MS).unref();
}

let pruning: Promise<void> | undefined;

const queues = new Map<string, Promise<unknown>>();

/** Lands the worktree's commits on its main checkout, one landing at a time per checkout. Never pushes. */
export function land(options: LandOptions): Promise<Landing> {
	const key = fs.realpathSync(options.tree.repo);
	const landing = (queues.get(key) ?? Promise.resolve()).then(() => landNow(options));
	queues.set(key, landing.then(undefined, () => undefined));
	return landing;
}
