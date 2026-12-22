import "../../../helpers.ts";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import { beforeEach, describe, test } from "vitest";
import { tempDir } from "../../../helpers.ts";
import { eventually, resetForks, start } from "../../../fork-harness.ts";
import { registerForkList } from "../../../../../src/llm_prompts/prompts/pi/extensions/pi-context/forks/list.ts";
import { LiveView } from "../../../../../src/llm_prompts/prompts/pi/extensions/pi-context/live-view.ts";
import { registryOf } from "../../../../../src/llm_prompts/prompts/pi/extensions/pi-context/registry.ts";

const repo = fs.realpathSync(tempDir("fork-retry-repo"));
execFileSync("git", ["init", "-q", repo]);
execFileSync("git", ["-C", repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "init"]);

const BAD = { task: "STUB_REPORT", role: "writer", name: "w", base: "no-such-ref" };

describe("a fork that did not start", () => {
	beforeEach(resetForks);

	test("is forgotten once a new fork takes its name", async () => {
		const first = await start(BAD, repo);
		assert.match(String(first.tool), /Fork w did not start/);
		const listing: Record<string, any> = {};
		registerForkList({ registerTool: (tool: any) => (listing[tool.name] = tool) } as any, new LiveView(registryOf()));
		const list = async () => (await listing.fork_list.execute("l", {}, undefined, undefined, first.ctx)).content[0].text as string;
		assert.match(await list(), /w did not start/);
		await start({ task: "STUB_REPORT", name: "w", model: "prov/cheap" }, repo);
		assert.doesNotMatch(await list(), /did not start/);
		await eventually(() => registryOf().all().find((run) => run.name === "w")?.state === "done");
		const resumed = await first.tools.fork_resume.execute("r", { name: "w" }, undefined, undefined, first.ctx).catch((error: Error) => error);
		assert.doesNotMatch(String(resumed instanceof Error ? resumed : resumed.content[0].text), /did not start|no-such-ref/);
		assert.equal(registryOf().all().filter((run) => run.name === "w").length, 1);
	});

	test("keeps its generated name when retried", async () => {
		const first = await start({ ...BAD, name: undefined }, repo);
		const name = /Fork (\S+) did not start/.exec(String(first.tool))?.[1];
		assert.ok(name);
		const retry = await first.tools.fork_resume.execute("r", { name }, undefined, undefined, first.ctx).catch((error: Error) => error);
		assert.match(String(retry), new RegExp(`Fork ${name} did not start`));
	});
});
