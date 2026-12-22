// The git steps that check a writer fork's commits and land them on the main checkout. Keep it free of pi, Claude Code and node: imports: every I/O goes through the deps given to makeLanding.

export const PUSH_REMOTE = "origin";
export const CANCELLED = "cancelled before landing";
export const CONTEXT_FILES = /^\?\? \.context(\/|$)/;
const FOLD_PREFIX = /^(?:fixup|squash|amend)! /m;
const SQUASH_SUFFIX = / \(#\d+\)$/;

/** @typedef {{ code: number, out: string }} Ran */
/** @typedef {{ type: "fork-done" } | { type: "fork-failed", reason: string } | { type: "fork-blocked", reason: string }} Event */
/**
 * @typedef {object} Worktree
 * @property {string} repo
 * @property {string} path
 * @property {string} [checkout] The git checkout the fork commits in, when it is a directory inside `path`.
 * @property {boolean} [provided] A worktree provider made the worktree, and removes it.
 * @property {string} branch
 * @property {string} base The branch the main checkout had when the worktree was made, and where the work lands.
 * @property {string} snapshot The main checkout's state when the worktree was made.
 * @property {boolean} [own] The writer's own branch, started from a base ref the caller named: its work lands only by being pushed.
 * @property {string} [start] The commit the base branch was at when the worktree was made, or where it left the upstream when the worktree left out its contribute copies.
 * @property {string} [replayed] The commit the worktree started at when it left out the contribute copies on the base: the base's other commits replayed on `start`. Landing rebases the commits after it onto the base.
 * @property {string} [held] Why the worktree holds the contribute copies on the base: it could not leave them out.
 * @property {string} [behind] Why the primary checkout of an own repo was not fast-forwarded to its remote before the worktree started: it is behind it.
 * @property {string} [pushedRef] The remote branch the writer's work was pushed to, when its name differs from the local branch.
 * @property {string} [pushedTip] The commit the fork branch was at when its work landed by a push to the `PUSH_REMOTE` branch of the same name.
 * @property {string} [backup] The name the kept local branch was renamed to, because it held commits the start ref lacks.
 */
/**
 * @typedef {object} Landing
 * @property {"landed" | "escalated"} state
 * @property {string} [sha]
 * @property {string} [reason]
 * @property {string} [note]
 * @property {boolean} [removed] The fork left the worktree clean, so it and its branch were removed.
 * @property {{ count: number, upstream: string }} [unpushed] For a kept worktree: how many commits of its branch neither the upstream nor a `PUSH_REMOTE` branch holds.
 */
/**
 * @typedef {object} LandOptions
 * @property {Worktree} tree
 * @property {Event} first What the fork's reply amounts to.
 * @property {string} [privateNames] Regex of private names, besides the home directory path, that must not land.
 * @property {AbortSignal} [signal] Once aborted, nothing more lands.
 * @property {boolean} [rebase] Rebases the fork's commits onto the base inside the landing queue when the base moved. A rebase that conflicts is undone.
 */
/**
 * @typedef {object} LandingDeps
 * @property {(cwd: string, args: string[], signal?: AbortSignal) => Promise<Ran>} git Runs git and never throws.
 * @property {(path: string) => Promise<boolean>} exists
 * @property {string} homedir
 * @property {(dir: string) => Promise<Ran>} removeProvided Has the worktree provider remove a worktree it made.
 */

/** @param {string} text */
const escapeRegExp = (text) => text.replace(/[.+?^${}()|[\]\\]/g, "\\$&");

/** The upstream branch of `cwd`: the one `origin/HEAD` names, else the first of `main`, `mainline` and `master` on the push remote that exists, else its `main`. One git call. @param {(cwd: string, args: string[]) => Promise<Ran>} run @param {string} cwd */
export async function upstreamOf(run, cwd) {
	const prefix = `refs/remotes/${PUSH_REMOTE}/`;
	const names = ["HEAD", "main", "mainline", "master"];
	const found = new Map((await run(cwd, ["for-each-ref", "--format=%(refname)\t%(symref:short)", ...names.map((name) => prefix + name)])).out.split("\n").filter(Boolean).map((line) => /** @type {[string, string]} */ (line.split("\t"))));
	const head = found.get(`${prefix}HEAD`)?.trim();
	if (head) return head;
	for (const name of names.slice(1)) if (found.has(prefix + name)) return `${PUSH_REMOTE}/${name}`;
	return `${PUSH_REMOTE}/main`;
}

const FORK_PARAMS = ["agent", "model", "branch", "base", "target", "from"];

/**
 * The landing steps, bound to the I/O in `deps`. The host's `forkParams` lists the params of its fork tool, and defaults to pi's.
 * @param {LandingDeps} deps
 * @param {{ forkParams?: string[] }} [host]
 */
export function makeLanding({ git: run, exists, homedir, removeProvided }, { forkParams = FORK_PARAMS } = {}) {
	/** @param {string} cwd @param {string[]} args */
	const git = (cwd, ...args) => run(cwd, args);
	/** @param {string} cwd */
	const upstream = (cwd) => upstreamOf(run, cwd);

	/** @param {string} cwd @param {string[]} args */
	async function gitOut(cwd, ...args) {
		const { code, out } = await git(cwd, ...args);
		if (code) throw new Error(`git ${args.join(" ")} failed: ${out.trim()}`);
		return out.trim();
	}

	/** @param {string} [extra] */
	const privateNames = (extra) => new RegExp([escapeRegExp(homedir), extra].filter(Boolean).join("|"));

	/** The main checkout's branch and uncommitted changes. @param {string} repo */
	const mainSnapshot = async (repo) => `${(await git(repo, "symbolic-ref", "-q", "--short", "HEAD")).out.trim() || (await gitOut(repo, "rev-parse", "HEAD"))}\n${await gitOut(repo, "status", "--porcelain")}`;

	/** The git checkout the fork commits in. @param {Worktree} tree */
	const checkoutOf = (tree) => tree.checkout ?? tree.path;

	/** @param {string} repo @param {string} branch */
	const hasLocal = async (repo, branch) => (await git(repo, "rev-parse", "--verify", "--quiet", `refs/heads/${branch}`)).code === 0;

	/** `ref` as a list, empty when it no longer resolves, as when a merge deleted the remote base branch. @param {string} cwd @param {string} ref @returns {Promise<string[]>} */
	const existing = async (cwd, ref) => ((await git(cwd, "rev-parse", "--verify", "--quiet", `${ref}^{commit}`)).code ? [] : [ref]);

	/** The refs whose commits are not the fork's own: its base, when it resolves, and the commit it was `replayed` on. @param {string} cwd @param {Worktree} tree */
	const notOwn = async (cwd, tree) => [...(await existing(cwd, tree.base)), ...(tree.replayed ? [tree.replayed] : [])];

	/** Reports the worktree's HEAD when it is not the fork's branch. @param {Worktree} tree */
	async function offBranch(tree) {
		const head = (await git(checkoutOf(tree), "symbolic-ref", "-q", "HEAD")).out.trim();
		return head === `refs/heads/${tree.branch}` ? undefined : `the worktree left ${tree.branch} for ${head || "a detached HEAD"}`;
	}

	/** @param {string} checkout @param {string} sha */
	const subjectOf = (checkout, sha) => gitOut(checkout, "log", "-1", "--format=%s", sha);
	/** The files a commit changes. @param {string} checkout @param {string} sha */
	const filesOf = async (checkout, sha) => (await gitOut(checkout, "diff-tree", "--no-commit-id", "--name-only", "-r", "--root", sha)).split("\n").filter(Boolean);

	/** Whether HEAD sits on the commit where the base left the upstream and holds every base commit the upstream lacks, none of them a merge: by patch-id, or as a fold, a fork commit with its subject that changes all its files. @param {string} checkout @param {string} base */
	async function rebasedOntoUpstream(checkout, base) {
		const up = await upstream(checkout);
		const forkPoint = await git(checkout, "merge-base", base, up);
		if (forkPoint.code || (await git(checkout, "merge-base", "--is-ancestor", forkPoint.out.trim(), "HEAD")).code) return false;
		if (await gitOut(checkout, "rev-list", "--merges", "-n1", base, "^HEAD", `^${up}`)) return false;
		const cherry = await git(checkout, "cherry", "HEAD", base, up);
		const missing = cherry.out.split("\n").filter((line) => line.startsWith("+ ")).map((line) => line.slice(2));
		if (cherry.code || !missing.length) return cherry.code === 0;
		const forkCommits = (await gitOut(checkout, "log", "--format=%H", `${up}..HEAD`)).split("\n").filter(Boolean);
		const folds = await Promise.all(forkCommits.map(async (sha) => ({ subject: await subjectOf(checkout, sha), files: new Set(await filesOf(checkout, sha)) })));
		for (const sha of missing) {
			const [subject, files] = [await subjectOf(checkout, sha), await filesOf(checkout, sha)];
			if (!folds.some((fold) => fold.subject === subject && files.every((file) => fold.files.has(file)))) return false;
		}
		return true;
	}

	/** The commit after which the fork's own commits start: its base, or the upstream when the fork rewrote the base's commits. @param {Worktree} tree */
	async function landFrom(tree) {
		const checkout = checkoutOf(tree);
		if ((await git(checkout, "merge-base", "--is-ancestor", tree.base, "HEAD")).code === 0) return tree.base;
		return (await rebasedOntoUpstream(checkout, tree.base)) ? await upstream(checkout) : undefined;
	}

	/** Returns why the fork's commits may not land on its base, or undefined when they may. @param {Worktree} tree @param {string} [extraNames] @returns {Promise<string | undefined>} */
	async function refusal(tree, extraNames) {
		if (!(await exists(checkoutOf(tree)))) return `the worktree is missing: ${checkoutOf(tree)} no longer exists`;
		const off = await offBranch(tree);
		if (off) return off;
		const checkout = checkoutOf(tree);
		if ((await gitOut(checkout, "status", "--porcelain")) !== "") return "the worktree has uncommitted changes";
		const from = await landFrom(tree);
		if (tree.replayed && from !== tree.base) return `the worktree left out the contribute copies on ${tree.base}, and its commits could not be rebased onto ${tree.base}; rebase the commits after ${tree.replayed.slice(0, 12)} onto it`;
		if (!from) return `the commits do not sit on the current ${tree.base}; rebase them onto it`;
		const range = `${from}..HEAD`;
		if (FOLD_PREFIX.test(await gitOut(checkout, "log", "--format=%s", range))) return "a fixup!, squash! or amend! commit is left; autosquash it first";
		const names = privateNames(extraNames);
		if (names.test(await gitOut(checkout, "log", "-p", "--format=%B", range))) return `the commits name a private path or name matching ${names.source}`;
		if ((await mainSnapshot(tree.repo)) !== tree.snapshot) return "the main checkout changed during the fork";
		return undefined;
	}

	/** Whether `branch` holds commits that neither `onto`, when it resolves, nor a `PUSH_REMOTE` branch has, and whose patch the upstream lacks. @param {string} repo @param {string} branch @param {string} onto */
	async function unmerged(repo, branch, onto) {
		if ((await gitOut(repo, "rev-list", "--count", `refs/heads/${branch}`, "--not", ...(await existing(repo, onto)), `--remotes=${PUSH_REMOTE}`)) === "0") return false;
		const cherry = await git(repo, "cherry", await upstream(repo), `refs/heads/${branch}`);
		return cherry.code !== 0 || /^\+ /m.test(cherry.out);
	}

	/** Removes the landed worktree and branch, and says what stayed. The branch is deleted without a merge check when `pushed`, or when the base or a remote branch holds all its commits. @param {Worktree} tree */
	async function cleanup(tree, pushed = false) {
		const removed = tree.provided ? await removeProvided(tree.path) : await git(tree.repo, "worktree", "remove", "--force", tree.path);
		const deleted = (await hasLocal(tree.repo, tree.branch)) ? await git(tree.repo, "branch", pushed || !(await unmerged(tree.repo, tree.branch, tree.base)) ? "-D" : "-d", tree.branch) : { code: 0, out: "" };
		const failed = [removed, deleted].filter(({ code }) => code).map(({ out }) => out.trim());
		return failed.length ? `cleanup left files: ${failed.join("; ")}` : undefined;
	}

	/** Why the worktree must stay: files besides untracked `.context` ones that removing it would lose. @param {Worktree} tree */
	async function keptFor(tree) {
		const lines = (await git(checkoutOf(tree), "status", "--porcelain")).out.split("\n").filter((line) => line && !CONTEXT_FILES.test(line));
		if (!lines.length) return undefined;
		return `kept: ${lines.every((line) => line.startsWith("??")) ? "untracked files" : "uncommitted changes"}: worktree kept at ${tree.path} on branch ${tree.branch}`;
	}

	/** Whether every commit of the fork branch is on `PUSH_REMOTE`: on one of its branches, or with its patch in the upstream. A failed fetch trusts none. @param {Worktree} tree */
	async function onRemote(tree) {
		const checkout = checkoutOf(tree);
		if ((await offBranch(tree)) || (await git(checkout, "fetch", "-q", "--prune", PUSH_REMOTE)).code) return false;
		const unpushed = await git(checkout, "rev-list", "--count", "HEAD", "--not", `--remotes=${PUSH_REMOTE}`);
		if (unpushed.code === 0 && unpushed.out.trim() === "0") return true;
		const cherry = await git(checkout, "cherry", await upstream(checkout), "HEAD");
		return cherry.code === 0 && !/^\+ /m.test(cherry.out);
	}

	/** Whether the base is the `PUSH_REMOTE` branch of the fork branch's name and a prune fetch finds it gone, or the fetch fails. @param {Worktree} tree */
	const ownRemoteGone = async (tree) => tree.base === `${PUSH_REMOTE}/${tree.branch}` && ((await git(checkoutOf(tree), "fetch", "-q", "--prune", PUSH_REMOTE)).code !== 0 || !(await existing(checkoutOf(tree), tree.base)).length);

	/** Whether an own branch's work is on its remote branch: every commit is in it or has its patch in it, or the remote branch is gone and the upstream holds the work. @param {Worktree} tree */
	async function ownLanded(tree) {
		const checkout = checkoutOf(tree);
		const remote = `${PUSH_REMOTE}/${tree.branch}`;
		const gone = await ownRemoteGone(tree);
		if (!gone && (await gitOut(checkout, "rev-list", "--count", "HEAD", "--not", ...(await existing(checkout, tree.base)))) === "0") return true;
		await git(checkout, "fetch", "-q", "--prune", PUSH_REMOTE);
		if ((await existing(checkout, remote)).length) {
			const cherry = await git(checkout, "cherry", remote, "HEAD");
			return cherry.code === 0 && !/^\+ /m.test(cherry.out);
		}
		const up = await upstream(checkout);
		return (await existing(checkout, up)).length > 0 && ((await git(checkout, "merge-base", "--is-ancestor", "HEAD", up)).code === 0 || (await landedOnUpstream(checkout)));
	}

	/** How many of the fork's own commits neither the upstream nor a `PUSH_REMOTE` branch holds. @param {Worktree} tree */
	async function unpushedOf(tree) {
		const up = await upstream(tree.repo);
		if (!(await hasLocal(tree.repo, tree.branch))) return { count: 0, upstream: up };
		return { count: Number(await gitOut(tree.repo, "rev-list", "--count", `refs/heads/${tree.branch}`, "--not", ...(await existing(tree.repo, up)), ...(await notOwn(tree.repo, tree)), `--remotes=${PUSH_REMOTE}`)) || 0, upstream: up };
	}

	/** Removes the worktree and its branch when the fork left no changes besides untracked `.context` files, every commit in it is on the remote, and a base that is the fork branch's remote branch still exists. Records the accepted tip of the remote branch it was pushed to, else the fork branch's `PUSH_REMOTE` branch, as `pushedTip`, so a resume continues from it. @param {Worktree} tree */
	async function dropIfClean(tree) {
		if (!(await exists(tree.path)) || (await ownRemoteGone(tree))) return false;
		const status = await git(checkoutOf(tree), "status", "--porcelain");
		const ahead = await git(checkoutOf(tree), "rev-list", "--count", "HEAD", "--not", ...(await notOwn(checkoutOf(tree), tree)));
		if (status.code || ahead.code || status.out.split("\n").some((line) => line && !CONTEXT_FILES.test(line))) return false;
		const committed = ahead.out.trim() !== "0";
		if (committed && !(await onRemote(tree))) return false;
		const tip = committed && !tree.own ? await acceptedTip(checkoutOf(tree), (await pushedTo(tree, undefined))?.remote ?? `${PUSH_REMOTE}/${tree.branch}`, await gitOut(checkoutOf(tree), "rev-parse", "HEAD")) : undefined;
		if ((await cleanup(tree, committed || tree.replayed !== undefined)) !== undefined) return false;
		if (tip) tree.pushedTip = tip;
		return true;
	}

	/** Each commit that `git log` prints for `args`, with its raw subject, commit time and changed files, from one git call. @param {string} checkout @param {string[]} args */
	const commitsOf = async (checkout, args) => (await gitOut(checkout, "log", "--no-renames", "--name-only", "--format=%x00%ct %s", ...args)).split("\0").filter(Boolean).map((chunk) => {
		const [head, ...files] = chunk.split("\n");
		const [time, subject] = head.split(/ (.*)/s);
		return { raw: subject ?? "", subject: (subject ?? "").replace(SQUASH_SUFFIX, ""), time: Number(time), files: files.filter(Boolean) };
	});

	/** Whether HEAD has own commits and the upstream holds each one: by patch-id, or as a later squash merge with its subject and every file it changes, or one squash merge with the first or last own subject, made after every own commit, with every file they change. Reads the refs as they are, without a fetch. @param {string} checkout */
	async function landedOnUpstream(checkout) {
		const up = await upstream(checkout);
		if ((await gitOut(checkout, "rev-list", "--count", `${up}..HEAD`)) === "0") return false;
		const cherry = await git(checkout, "cherry", up, "HEAD");
		if (cherry.code) return false;
		const shas = cherry.out.split("\n").filter((line) => line.startsWith("+ ")).map((line) => line.slice(2));
		if (!shas.length) return true;
		const own = await commitsOf(checkout, ["--no-walk=unsorted", ...shas]);
		const floor = await gitOut(checkout, "merge-base", up, "HEAD");
		const squashes = (await commitsOf(checkout, [`${floor}..${up}`])).filter((commit) => SQUASH_SUFFIX.test(commit.raw));
		const holds = (/** @type {{ files: string[], time: number }} */ squash, /** @type {typeof own} */ commits) => commits.every(({ time, files }) => squash.time >= time && files.every((file) => squash.files.includes(file)));
		const ends = new Set([own[0].subject, own[own.length - 1].subject]);
		return own.every((commit) => squashes.some((squash) => squash.subject === commit.subject && holds(squash, [commit]))) || squashes.some((squash) => ends.has(squash.subject) && holds(squash, own));
	}

	/** Removes a worktree and its branch when it is on that branch, has no changes besides untracked `.context` files, and `landedOnUpstream` holds. Fetch first: it reads the refs as they are. @param {Pick<Worktree, "repo" | "path" | "branch">} tree */
	async function dropIfLanded(tree) {
		const kept = { ...tree, base: await upstream(tree.path), snapshot: "" };
		const status = await git(tree.path, "status", "--porcelain");
		if (status.code || status.out.split("\n").some((line) => line && !CONTEXT_FILES.test(line)) || (await offBranch(kept)) || !(await landedOnUpstream(tree.path))) return false;
		return (await cleanup(kept, true)) === undefined;
	}

	/** The commit the worktree's HEAD was at when it last switched to `head`, or undefined when it never switched to it. @param {string} checkout @param {string} head */
	async function switchedAt(checkout, head) {
		const short = head.replace(/^refs\/heads\//, "");
		const entries = (await git(checkout, "reflog", "--format=%H %gs", "HEAD")).out.split("\n");
		return entries.find((entry) => entry.endsWith(` to ${short}`) && entry.includes(" checkout: moving from "))?.split(" ")[0];
	}

	/** Rebases the fork's clean worktree onto its base, only the commits after `replayed` when it is set, and leaves it as it was when the base no longer descends from the commit the fork started at, the rebase conflicts, or it would drop one of the fork's commits, as the base holds its changes, and then returns why, to keep the fork's branch and worktree, or the files the rebase conflicts in. @param {Worktree} tree @returns {Promise<string | string[] | undefined>} */
	async function rebaseOntoBase(tree) {
		const checkout = checkoutOf(tree);
		if (!tree.start || (await git(checkout, "merge-base", "--is-ancestor", tree.start, tree.base)).code || (await offBranch(tree)) || (await gitOut(checkout, "status", "--porcelain")) !== "" || [tree.base, tree.replayed ? tree.base : await upstream(checkout)].includes(/** @type {string} */ (await landFrom(tree)))) return;
		const from = tree.replayed ?? tree.base;
		const own = async (/** @type {string} */ range) => (await gitOut(checkout, "log", "--no-merges", "--reverse", "--format=%H%x00%s", range)).split("\n").filter(Boolean).map((line) => {
			const [sha, subject] = line.split("\0");
			return { sha: sha.slice(0, 7), subject };
		});
		const [head, before] = [await gitOut(checkout, "rev-parse", "HEAD"), await own(`${from}..HEAD`)];
		if ((await git(checkout, "rebase", "-q", ...(tree.replayed ? ["--onto", tree.base, tree.replayed] : [tree.base]))).code) {
			const files = (await git(checkout, "diff", "--name-only", "--diff-filter=U")).out.split("\n").filter(Boolean);
			await git(checkout, "rebase", "--abort");
			return files.length ? files : undefined;
		}
		const kept = (await own(`${tree.base}..HEAD`)).map((commit) => commit.subject);
		const gone = before.filter((commit) => {
			const at = kept.indexOf(commit.subject);
			if (at >= 0) kept.splice(at, 1);
			return at < 0;
		});
		if (!gone.length) return;
		const reset = await git(checkout, "reset", "-q", "--keep", head);
		const why = `the rebase onto ${tree.base} dropped ${gone.length} of ${before.length} commits (${gone.map((commit) => `${commit.sha} ${commit.subject}`).join("; ")}), as ${tree.base} already holds their changes; check whether they already landed`;
		return reset.code ? `${why}. Resetting the fork branch to ${head.slice(0, 7)} failed: ${reset.out.trim()}` : why;
	}

	/** The tip of the remote branch `remote`, such as `origin/<branch>`, when it holds `sha` or has its tree, as a landing by push accepts it. @param {string} checkout @param {string} remote @param {string} sha */
	async function acceptedTip(checkout, remote, sha) {
		const tip = (await git(checkout, "rev-parse", "--verify", "--quiet", `refs/remotes/${remote}^{commit}`)).out.trim();
		if (!tip) return undefined;
		if ((await git(checkout, "merge-base", "--is-ancestor", sha, tip)).code === 0) return tip;
		return (await gitOut(checkout, "rev-parse", `${tip}^{tree}`)) === (await gitOut(checkout, "rev-parse", `${sha}^{tree}`)) ? tip : undefined;
	}

	/** The remote branch other than the base that holds the tip, or else its tree by `treeOnRemote`, of the branch the worktree is on, the fork branch or one the fork switched to and committed on, when the worktree is clean and has commits past the base. Only refs of `PUSH_REMOTE` count, and a failed fetch trusts none. @param {Worktree} tree */
	async function pushedTo(tree, /** @type {AbortSignal | undefined} */ signal) {
		const checkout = checkoutOf(tree);
		const head = (await git(checkout, "symbolic-ref", "-q", "HEAD")).out.trim();
		if (!head || (await gitOut(checkout, "status", "--porcelain")) !== "" || (await gitOut(checkout, "rev-list", "--count", head, "--not", ...(await notOwn(checkout, tree)))) === "0") return undefined;
		if (head !== `refs/heads/${tree.branch}` && (await switchedAt(checkout, head)) === (await gitOut(checkout, "rev-parse", head))) return undefined;
		if ((await run(checkout, ["fetch", "-q", "--prune", PUSH_REMOTE], signal)).code) return undefined;
		const contains = await run(checkout, ["branch", "-r", "--list", `${PUSH_REMOTE}/*`, "--contains", head, "--format=%(refname:short)"], signal);
		const candidates = (/** @type {string[]} */ names) => names.filter((name) => name && !name.endsWith("/HEAD") && name !== tree.base && !name.endsWith(`/${tree.base}`));
		const remote = candidates(contains.out.split("\n"))[0] ?? (await treeOnRemote(checkout, head, tree.base, candidates, signal));
		return remote ? { remote, head } : undefined;
	}

	/** The first `PUSH_REMOTE` branch, the upstream of `head`, then `PUSH_REMOTE/<head>`, then the rest by newest commit, whose tip's tree is the tree of `head`, when that tree differs from the tree of `base`. @param {string} checkout @param {string} head @param {string} base @param {(names: string[]) => string[]} candidates @param {AbortSignal | undefined} signal */
	async function treeOnRemote(checkout, head, base, candidates, signal) {
		const branch = head.replace("refs/heads/", "");
		const [tree, upstream, refs] = await Promise.all([run(checkout, ["rev-parse", `${head}^{tree}`], signal), run(checkout, ["rev-parse", "--abbrev-ref", `${branch}@{upstream}`], signal), run(checkout, ["for-each-ref", "--sort=-committerdate", "--format=%(refname:short) %(tree)", `refs/remotes/${PUSH_REMOTE}`], signal)]);
		if (!tree.out.trim() || (await run(checkout, ["rev-parse", `${base}^{tree}`], signal)).out.trim() === tree.out.trim()) return undefined;
		const tips = new Map(refs.out.split("\n").filter(Boolean).map((row) => /** @type {[string, string]} */ (row.split(" "))));
		return candidates([upstream.out.trim(), `${PUSH_REMOTE}/${branch}`, ...tips.keys()]).find((name) => !signal?.aborted && tips.get(name) === tree.out.trim());
	}

	/** The remote branch the work was pushed to: the branch's upstream when it is `remote` or holds `head`. @param {Worktree} tree @param {{ remote: string, head: string }} pushed */
	async function pushedRefOf(tree, { remote, head }) {
		const checkout = checkoutOf(tree);
		const upstream = (await git(checkout, "rev-parse", "--abbrev-ref", `${tree.branch}@{upstream}`)).out.trim();
		if (upstream.startsWith(`${PUSH_REMOTE}/`) && (upstream === remote || (await git(checkout, "merge-base", "--is-ancestor", head, upstream)).code === 0)) return upstream;
		return undefined;
	}

	/** The base, when the fork moved it from the commit it started at to its own clean HEAD by a push. A failed fetch trusts none. @param {Worktree} tree */
	async function pushedToBase(tree) {
		const checkout = checkoutOf(tree);
		if (!tree.start || !tree.base.startsWith(`${PUSH_REMOTE}/`) || (await gitOut(checkout, "status", "--porcelain")) !== "" || (await git(checkout, "fetch", "-q", "--prune", PUSH_REMOTE)).code) return undefined;
		const head = await gitOut(checkout, "rev-parse", "HEAD");
		const base = (await existing(checkout, tree.base)).length ? await gitOut(checkout, "rev-parse", tree.base) : "";
		return head === base && head !== tree.start ? { remote: tree.base, head } : undefined;
	}

	/** Lands the worktree's commits on its main checkout now, without a queue. Never pushes. @param {LandOptions} options @returns {Promise<Landing>} */
	async function landNow({ tree, first, privateNames: extraNames, signal, rebase }) {
		/** @param {string} reason @param {boolean} [keep] Keeps the worktree and branch, as the fork still holds commits that landed in the base in another form. @returns {Promise<Landing>} */
		const escalate = async (reason, keep = false) => (!keep && (await dropIfClean(tree)) ? { state: "escalated", reason, removed: true } : { state: "escalated", reason, removed: false, unpushed: await unpushedOf(tree) });
		if (signal?.aborted) return escalate(CANCELLED);
		if (first.type === "fork-failed") return escalate(`fork failed: ${first.reason}`);
		if (first.type === "fork-blocked") return escalate(`fork is blocked: ${first.reason}`);
		const pushed = (await pushedTo(tree, signal)) ?? (await pushedToBase(tree));
		if (signal?.aborted) return escalate(CANCELLED);
		if (pushed && pushed.head !== `refs/heads/${tree.branch}` && (await hasLocal(tree.repo, tree.branch)) && (await unmerged(tree.repo, tree.branch, tree.base))) return escalate(`pushed ${pushed.remote} but kept ${tree.branch} with unpushed commits`);
		if (pushed) tree.pushedRef = await pushedRefOf(tree, pushed);
		const sha = pushed && (await gitOut(checkoutOf(tree), "rev-parse", pushed.head));
		if (pushed) tree.pushedTip = pushed.head === `refs/heads/${tree.branch}` ? await acceptedTip(checkoutOf(tree), pushed.remote, /** @type {string} */ (sha)) : undefined;
		if (pushed) return { state: "landed", sha, note: [`landed on ${pushed.remote} by push`, await cleanup(tree, true)].filter(Boolean).join("; ") };
		if (tree.own) return (await ownLanded(tree)) ? { state: "landed", note: (await keptFor(tree)) ?? (await cleanup(tree)) } : escalate(`${tree.branch} was not pushed`);
		const dropped = (rebase || tree.replayed) && (await rebaseOntoBase(tree));
		if (Array.isArray(dropped)) return escalate(`rebasing onto ${tree.base} conflicts in ${dropped.join(", ")}: resume the fork to rebase onto ${tree.base}, keep both changes and re-run its checks`);
		if (dropped) return escalate(dropped, true);
		const reason = await refusal(tree, extraNames);
		if (reason) return escalate(reason);
		const checkout = checkoutOf(tree);
		if ((await gitOut(checkout, "rev-list", "--count", `${tree.base}..HEAD`)) === "0") return { state: "landed", note: await cleanup(tree) };
		const tracked = (await git(tree.repo, "rev-parse", "--abbrev-ref", `${tree.base}@{upstream}`)).out.trim();
		if (tracked.startsWith(`${PUSH_REMOTE}/`)) return escalate(`${tree.base} tracks ${tracked}, so landing there leaves commits on no remote. The fork keeps ${tree.branch}. ${forkParams.includes("branch") ? "Give the fork a branch to land it" : `Push ${tree.branch} or land it by hand`}`);
		if (signal?.aborted) return escalate(CANCELLED);
		const fetched = await run(tree.repo, ["fetch", "-q", checkout, "HEAD"], signal);
		if (fetched.code) return escalate(`could not fetch ${tree.branch} from ${checkout}: ${fetched.out.trim()}`);
		const rebased = (await landFrom(tree)) !== tree.base;
		if (signal?.aborted) return escalate(CANCELLED);
		const merged = await git(tree.repo, ...(rebased ? ["reset", "-q", "--keep", "FETCH_HEAD"] : ["merge", "--ff-only", "-q", "FETCH_HEAD"]));
		if (merged.code && (await git(tree.repo, "merge-base", "--is-ancestor", "HEAD", "FETCH_HEAD")).code === 0)
			return escalate(`uncommitted changes in the main checkout block landing ${tree.branch}: ${merged.out.trim()}`);
		if (merged.code) return escalate(`${tree.base} moved during the fork; land ${tree.branch} by hand`);
		return { state: "landed", sha: await gitOut(tree.repo, "rev-parse", "HEAD"), note: await cleanup(tree) };
	}

	return { gitOut, mainSnapshot, checkoutOf, hasLocal, existing, unmerged, refusal, dropIfClean, landedOnUpstream, dropIfLanded, landNow };
}
