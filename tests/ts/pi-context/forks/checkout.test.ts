import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { test } from "vitest";
import { tempDir, useEnv } from "../../helpers.ts";
import { Background } from "../../../../src/llm_prompts/prompts/pi/extensions/pi-context/background.ts";
import { registerFork } from "../../../../src/llm_prompts/prompts/pi/extensions/pi-context/fork.ts";
import { checkoutOf } from "../../../../src/llm_prompts/prompts/pi/extensions/pi-context/forks/dir/checkout.ts";

const [agentDir, workspace] = ["agent", "workspace"].map((name) => fs.realpathSync(tempDir(`fork-checkout-${name}`)));
useEnv({ PI_CODING_AGENT_DIR: agentDir, PI_CONTEXT_CHILD: undefined, PI_CONTEXT_SLOTS_DIR: undefined });
fs.mkdirSync(path.join(agentDir, "pi-context"));
fs.writeFileSync(path.join(agentDir, "pi-context", "forks.json"), JSON.stringify({ requireTier: false }));

test("uses the one checkout below a non-checkout directory as a writer's checkout", async () => {
	const root = fs.realpathSync(tempDir("fork-checkout-one"));
	const pkg = path.join(root, "src", "Pkg");
	fs.mkdirSync(pkg, { recursive: true });
	execFileSync("git", ["init", "-q", pkg]);
	assert.equal(await checkoutOf(root, true), pkg);
	assert.equal(await checkoutOf(root, false), undefined);
});

test("refuses a writer in a directory that is not a git checkout but holds several, naming them", async () => {
	const root = fs.realpathSync(tempDir("fork-checkout-two"));
	const pkgs = ["A", "B"].map((name) => path.join(root, "src", name));
	for (const pkg of pkgs) {
		fs.mkdirSync(pkg, { recursive: true });
		execFileSync("git", ["init", "-q", pkg]);
	}
	await assert.rejects(checkoutOf(root, true), new RegExp(`^Error: ${root} is not a git checkout but holds the checkouts ${pkgs.join(", ")}: pass one as target, so the writer gets its own worktree$`));
});

test("lets a writer work in a directory that holds only linked worktrees", async () => {
	const repo = fs.realpathSync(tempDir("fork-checkout-repo"));
	execFileSync("git", ["init", "-q", repo]);
	execFileSync("git", ["-C", repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "init"]);
	const root = fs.realpathSync(tempDir("fork-checkout-worktrees"));
	for (const name of ["A", "B"]) execFileSync("git", ["-C", repo, "worktree", "add", "-q", "-b", name, path.join(root, "src", name)]);
	assert.equal(await checkoutOf(root, true), undefined);
});

test("lets a writer work in a linked worktree with uncommitted work, as it works there in place", async () => {
	const repo = fs.realpathSync(tempDir("fork-dirty-repo"));
	execFileSync("git", ["init", "-q", repo]);
	execFileSync("git", ["-C", repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "init"]);
	const tree = path.join(fs.realpathSync(tempDir("fork-dirty-trees")), "kept");
	execFileSync("git", ["-C", repo, "worktree", "add", "-q", "-b", "kept", tree]);
	fs.writeFileSync(path.join(tree, "work.txt"), "x");
	assert.equal(await checkoutOf(tree, true, true), tree);
	assert.equal(await checkoutOf(tree, false, true, true), tree);
});

test("refuses a writer given a base for a linked worktree with uncommitted work, naming the remedy", async () => {
	const repo = fs.realpathSync(tempDir("fork-dirty-base-repo"));
	execFileSync("git", ["init", "-q", repo]);
	execFileSync("git", ["-C", repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "init"]);
	const tree = path.join(fs.realpathSync(tempDir("fork-dirty-base-trees")), "kept");
	execFileSync("git", ["-C", repo, "worktree", "add", "-q", "-b", "kept", tree]);
	assert.equal(await checkoutOf(tree, true, true, true), tree);
	fs.writeFileSync(path.join(tree, "work.txt"), "x");
	await assert.rejects(checkoutOf(tree, true, true, true), /holds uncommitted changes.*commit them there first.*git add -N \.` and .*git diff --binary HEAD > <file>.*outside the checkout.*git apply <file>/);
	assert.equal(await checkoutOf(tree, true), tree);
	assert.equal(await checkoutOf(tree, false, true, true), tree);
});

test("refuses a writer whose target is the update resolve worktree, naming fai-prompts update as its owner", async () => {
	const repo = fs.realpathSync(tempDir("fork-resolve-repo"));
	execFileSync("git", ["init", "-q", repo]);
	execFileSync("git", ["-C", repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "init"]);
	const tree = path.join(repo, ".git", "llm-prompts-resolve");
	execFileSync("git", ["-C", repo, "worktree", "add", "-q", "-b", "resolve", tree]);
	fs.writeFileSync(path.join(tree, "work.txt"), "x");
	await assert.rejects(checkoutOf(tree, true, true), (error: Error) => /fai-prompts update/.test(error.message) && /git add/.test(error.message) && !/commit them there|git apply/.test(error.message));
});

test("starts a writer from a non-checkout directory holding one checkout in a worktree off that checkout", async () => {
	const root = fs.realpathSync(tempDir("fork-nested-e2e"));
	const pkg = path.join(root, "src", "Pkg");
	fs.mkdirSync(pkg, { recursive: true });
	execFileSync("git", ["init", "-q", pkg]);
	execFileSync("git", ["-C", pkg, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "init"]);
	const tools: Record<string, any> = {};
	const pi = { on: () => {}, registerTool: (tool: any) => (tools[tool.name] = tool), appendEntry: () => {}, sendMessage: () => {}, getThinkingLevel: () => "high", getSettings: () => ({}), getActiveTools: () => ["read"], getAllTools: () => [] } as any;
	registerFork(pi, [process.execPath, path.join(import.meta.dirname, "../../fixtures/fork-stub.mjs")], new Background(pi), async () => "SUMMARY");
	const ctx = { cwd: root, isIdle: () => true, tools: [], getSystemPrompt: () => "", model: { provider: "prov", id: "mod" }, modelRegistry: { find: () => ({ contextWindow: 200_000 }), getAvailable: () => [] }, getContextUsage: () => ({ tokens: 1000, contextWindow: 200_000, percent: 0 }), sessionManager: { getBranch: () => [], getHeader: () => ({ type: "session", version: 3, id: "main-id", timestamp: "t", cwd: root }), getSessionId: () => "main-id" } };
	await tools.fork.execute("call-id", { task: "STUB_INSPECT", role: "writer", name: "nested" }, undefined, undefined, ctx);
	const trees = execFileSync("git", ["-C", pkg, "worktree", "list", "--porcelain"], { encoding: "utf8" });
	assert.match(trees, /branch refs\/heads\/fork\/nested/);
});
