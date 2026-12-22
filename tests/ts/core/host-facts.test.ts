import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import fs from "node:fs";
import { describe, test } from "vitest";
import { consultDescription } from "../../../src/llm_prompts/prompts/pi/extensions/core/consult.js";
import { failureWatch } from "../../../src/llm_prompts/prompts/pi/extensions/core/failures/index.js";
import { makeLanding } from "../../../src/llm_prompts/prompts/pi/extensions/core/landing.js";
import { turnWaste } from "../../../src/llm_prompts/prompts/pi/extensions/core/watcher/turn-waste.js";
import { watcherRegistry } from "../../../src/llm_prompts/prompts/pi/extensions/core/watcher/index.js";
import { commit, done, git, originRepo, writer } from "../merge-helpers.ts";

const forks = (values: Record<string, unknown> = {}) => (key: string) => values[key];
const failNote = (host?: object, text = "Script failed: boom") => {
	const watch = failureWatch(host);
	watch.result({ toolName: "codemode", input: {}, isError: true, text });
	return watch.note();
};

const gitDeps = {
	git: async (cwd: string, args: string[]) => {
		const run = spawnSync("git", args, { cwd, encoding: "utf8" });
		return { code: run.status ?? 1, out: `${run.stdout}${run.stderr}` };
	},
	exists: async (dir: string) => fs.existsSync(dir),
	homedir: "/home/u",
	removeProvided: async () => ({ code: 0, out: "" }),
};

let landings = 0;

async function noBranchLanding(host?: object) {
	const name = `host-facts-${landings++}`;
	const repo = originRepo(name);
	git(repo, "branch", "--set-upstream-to=origin/main", "main");
	const tree = await writer(repo, name);
	commit(tree.path, "a.txt", "1", "fork work");
	const landing = await makeLanding(gitDeps, host).landNow({ tree, first: done });
	return { ...landing, reason: landing.reason?.replaceAll(name, "host-facts") };
}

describe("host facts", () => {
	test("a host that passes no facts, or only pi's, gets the same failure note and landing text", async () => {
		assert.equal(failNote({}), failNote());
		assert.match(failNote() ?? "", /already owns the class, steer that agent or `work link` that ask instead, which marks the class covered\./);
		assert.match((await noBranchLanding({})).reason ?? "", /give the fork a branch/i);
		assert.equal((await noBranchLanding({})).reason, (await noBranchLanding()).reason);
	});

	test("a host's steer tool is the one the failure note names", () => {
		const note = failNote({ steerTool: "fork_resume" }) ?? "";
		assert.doesNotMatch(note, /fork_steer/);
		assert.match(note, /fork_resume/);
	});

	test("a host's exit-line pattern decides which failed bash calls count as no match", () => {
		const watch = failureWatch({ exitLine: /^Exit code (\d+)[ \t]*$/gm });
		watch.result({ toolName: "bash", input: { command: "grep needle file" }, isError: true, text: "Exit code 1" });
		assert.equal(watch.note(), undefined);
	});

	test("a host without a fork branch param makes the landing escalation say to land by hand", async () => {
		const reason = (await noBranchLanding({ forkParams: ["agent", "model", "target"] })).reason ?? "";
		assert.doesNotMatch(reason, /give the fork a branch/i);
		assert.match(reason, /by hand|push/i);
	});

	test("a watcher that is quiet while AFK is skipped while the host says the session is AFK", () => {
		const read = forks({ agreeabilityWatcher: true });
		const quiet = (host: object) => watcherRegistry(read, host).find(({ name }) => name === "agreeability")!;
		assert.equal(quiet({ afk: () => true }).on, false);
		assert.equal(quiet({ afk: () => false }).on, true);
		let afk = false;
		const watcher = quiet({ afk: () => afk });
		assert.equal(watcher.on, true);
		afk = true;
		assert.equal(watcher.on, false);
		afk = false;
		assert.equal(watcher.on, true);
	});

	test("a host with no asks gets an overlap_fork flag text that names no ask", () => {
		const flag = (host: object) => watcherRegistry(forks(), host).find(({ name }) => name === "work")!.meaning.match(/overlap_fork: [^.]*\./)?.[0] ?? "";
		assert.match(flag({}), /ask/);
		assert.doesNotMatch(flag({ asks: false }), /ask/);
	});

	test("a path read twice through the host's read tool names is reported as a repeat", () => {
		const delta = ["call Read " + JSON.stringify({ file_path: "/a.txt" }), "call Read " + JSON.stringify({ file_path: "/a.txt", offset: 5 })].join("\n");
		assert.match(turnWaste(delta, { readTools: { names: ["Read"], pathKey: "file_path" } }), /read \/a\.txt 2 times/i);
	});

	test("the consult description claims maximum effort only where the host sets an effort", () => {
		assert.match(consultDescription({ effort: "max" }), /maximum thinking effort/);
		assert.doesNotMatch(consultDescription({}), /maximum thinking effort/);
	});
});
