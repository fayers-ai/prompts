// Registers the context sources a watcher can name: work-asks (open asks of this and other sessions), forks (live forks that staff no ask), memory-tasks, github-issues, tracked-projects (the memory project of the folder, whose tasks need an issue or ticket where its origin repo, its origin host/path or its own name matches ownRepos), and recent-replies (the last lead replies with the user answer to each), and turn-waste (calls of the turn that repeat, differ only in numbers, page by offset or read a path again).
// Config: ownRepos in pi-context/forks.json (from `own_repos` under `[work]` in config.toml)
// Env: MCP_MEMORY_URL (the memory server for memory-tasks, else the memory server of mcp.json, else port 8000)
import { branchOf } from "../pi-context/branch.ts";
import fs from "node:fs";
import path from "node:path";
import { getAgentDir, type ExtensionAPI, type ExtensionContext } from "@earendil-works/pi-coding-agent";
import { isOwnRepo, listedRepos } from "../core/repos/own-repos.js";
import { registerSource, turnWaste } from "../core/watcher/index.js";
import { GH_TIMEOUT_MS, githubIssues, issueListArgs, memoryCall, memoryTasks, memoryUrl, projectOf, recentReplies, shortlist } from "../core/readers/index.js";
import { installedValue } from "../pi-context/installed.ts";
import { originPath, originRepo } from "../pi-context/work/issue-note.ts";
import { registryOf } from "../pi-context/registry.ts";
import { askOf } from "../pi-context/work/rows.ts";
import { readFile, repoDir } from "../pi-context/work/store.ts";

const readText = (file: string) => (fs.existsSync(file) ? fs.readFileSync(file, "utf8") : undefined);

export default function (pi: ExtensionAPI) {
	let session: Pick<ExtensionContext, "cwd" | "sessionManager"> | undefined;
	const cwd = () => session?.cwd ?? process.cwd();
	pi.on("session_start", (_event, ctx) => {
		session = ctx;
	});

	const openAsks = () => {
		const dir = repoDir(cwd());
		const files = fs.existsSync(dir) ? fs.readdirSync(dir).filter((name) => name.endsWith(".json")) : [];
		return files.flatMap((name) => readFile(path.join(dir, name)).rows).filter((row) => row.status !== "done");
	};

	registerSource("turn-waste", async (delta) => turnWaste(delta));
	registerSource("work-asks", async (delta) => shortlist(openAsks().map((row) => ({ id: row.key, title: row.text })), delta));
	registerSource("forks", async (delta) => {
		const rows = openAsks();
		return shortlist(registryOf().live().filter((run) => askOf(rows, run) === undefined).map((run) => ({ id: run.name, title: run.task })), delta);
	});
	const call = memoryCall(memoryUrl(process.env.MCP_MEMORY_URL, readText(path.join(getAgentDir(), "mcp.json"))));
	const ownRepos = () => (installedValue("ownRepos") as string[] | undefined) ?? [];
	registerSource("memory-tasks", memoryTasks({ cwd, call }));
	registerSource("recent-replies", async () => recentReplies(session ? branchOf(session.sessionManager) : []));
	registerSource("tracked-projects", async () => {
		const patterns = ownRepos();
		if (!patterns.length) return "";
		const origins = [originRepo(cwd()), originPath(cwd())].flatMap((name) => name ?? []);
		const named = await projectOf(cwd(), call);
		const project = origins.some((name) => isOwnRepo(name, patterns)) || (named && isOwnRepo(named, patterns)) ? named : undefined;
		return project ? `\n\nTasks of these projects need an issue or ticket: ${project}` : "";
	});
	registerSource("github-issues", githubIssues({
		repos: () => listedRepos(ownRepos()),
		list: async (repo) => JSON.parse((await pi.exec("gh", issueListArgs(repo), { timeout: GH_TIMEOUT_MS })).stdout),
	}));
}
