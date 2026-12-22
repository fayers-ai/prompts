import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { afterAll, afterEach, beforeEach, describe, test, vi } from "vitest";
import { tempDir, useEnv } from "../../helpers.ts";
import { decide, ROLES } from "../../../../src/llm_prompts/prompts/pi/extensions/pi-context/roles.ts";
import { WORKSPACE_PROVIDER } from "../../../../src/llm_prompts/prompts/pi/extensions/pi-context/merge.ts";
import { registerWorkspaceProvider, settingsProvider } from "../../../../src/llm_prompts/prompts/pi/extensions/pi-context/git/workspace.ts";
import { Background } from "../../../../src/llm_prompts/prompts/pi/extensions/pi-context/background.ts";
import { registryOf } from "../../../../src/llm_prompts/prompts/pi/extensions/pi-context/registry.ts";
import { FORKS_FILE, fork, resetForks, writeForks } from "../../fork-harness.ts";

describe("workspace provider from settings", () => {
	const registered = globalThis as { [WORKSPACE_PROVIDER]?: unknown };
	useEnv({ PI_CONTEXT_TEST_CMD: "true" });
	const root = fs.realpathSync(tempDir("pi-context-wsset"));
	afterAll(() => fs.rmSync(root, { recursive: true }));
	const configure = (settings: object) => {
		writeForks(settings);
		registerWorkspaceProvider();
	};
	const all = { workspaceMarker: "WS", workspaceCreate: "mkdir -p {path}", workspaceRemove: "rm -r {path}" };
	beforeEach(() => {
		resetForks();
		delete registered[WORKSPACE_PROVIDER];
		for (const pkg of ["pkg", "pkg2"]) fs.mkdirSync(path.join(root, pkg, ".git"), { recursive: true });
		fs.writeFileSync(path.join(root, "WS"), "");
	});
	afterEach(() => fs.rmSync(FORKS_FILE, { force: true }));

	test("a writer targeting the marked root starts in its made worktree and may write there", async () => {
		configure(all);
		const { tool } = await fork({ task: "STUB_INSPECT", role: "writer", name: "one", target: root }, root);
		const made = path.join(root, "worktrees", "fork-one");
		const seen = JSON.parse(tool.content[0].text.split("\n")[0]);
		assert.deepEqual([seen.cwd, seen.handshake.worktree, tool.details.merge], [made, made, undefined]);
		assert.equal(decide(ROLES.writer, "write", { path: path.join(made, "pkg", "a.txt") }, seen.handshake.worktree), undefined);
		assert.ok(decide(ROLES.writer, "write", { path: "/opt/other/a.txt" }, seen.handshake.worktree));
	});

	test("without the settings the provider claims nothing and the root is refused", async () => {
		configure({});
		assert.equal(await settingsProvider.claims(root), false);
		const { tool } = await fork({ task: "STUB_WRITE", role: "writer", name: "two", target: root }, root);
		assert.match(String(tool.message ?? tool.content?.[0]?.text), /checkout/);
	});

	test("another extension's provider stays", () => {
		const other = { claims: async () => false, create: async () => ({ path: "" }), remove: async () => undefined };
		registered[WORKSPACE_PROVIDER] = other;
		configure(all);
		assert.equal(registered[WORKSPACE_PROVIDER], other);
	});

	test("a failing create command fails the fork with its error", async () => {
		configure({ ...all, workspaceCreate: "echo nope >&2; exit 3" });
		const { tool } = await fork({ task: "STUB_WRITE", role: "writer", name: "three", target: root }, root);
		assert.match(String(tool.message), /nope/);
	});

	test("settings written after load make the registered provider claim the root", async () => {
		configure({});
		writeForks(all);
		assert.equal(await settingsProvider.claims(root), true);
	});

	test("a writer whose run fails after the worktree is made keeps the worktree and names it", async () => {
		const removed = path.join(root, "removed.txt");
		fs.rmSync(removed, { force: true });
		configure({ ...all, workspaceRemove: `touch ${removed}` });
		// The delegate run rejects as the child attaches, after the child started: the failed-run path, not a child that ends.
		const attach = vi.spyOn(Background.prototype, "attach").mockImplementation(() => {
			throw new Error("boom");
		});
		let tool;
		try {
			({ tool } = await fork({ task: "STUB_INSPECT", role: "writer", name: "crashy", target: root }, root));
		} finally {
			attach.mockRestore();
		}
		const made = path.join(root, "worktrees", "fork-crashy");
		assert.equal(tool.details.state, "failed");
		assert.ok(fs.existsSync(made));
		assert.equal(fs.existsSync(removed), false);
		assert.ok(tool.details.digest.includes(`[workspace kept: ${made}]`), tool.details.digest);
	});

	test("remove runs the command in the root with {root} and {path}", async () => {
		const out = path.join(root, "removed.txt");
		configure({ ...all, workspaceRemove: `echo {root} {path} > ${out}` });
		await settingsProvider.remove(path.join(root, "worktrees", "fork-x"));
		assert.equal(fs.readFileSync(out, "utf8").trim(), `${root} ${path.join(root, "worktrees", "fork-x")}`);
	});

	test("a root with a space and a quote is passed whole", async () => {
		const odd = path.join(root, "my ws's");
		fs.mkdirSync(odd, { recursive: true });
		fs.writeFileSync(path.join(odd, "WS"), "");
		configure(all);
		const made = await settingsProvider.create(odd, "q");
		assert.equal(made.path, path.join(odd, "worktrees", "fork-q"));
		assert.ok(fs.existsSync(made.path));
	});

	test("fork_resume of a finished writer reuses its worktree", async () => {
		configure(all);
		const { tools, ctx } = await fork({ task: "STUB_REPORT", role: "writer", name: "again", target: root }, root);
		const made = path.join(root, "worktrees", "fork-again");
		fs.writeFileSync(path.join(made, "kept.txt"), "");
		await tools.fork_resume.execute("c2", { name: "again", task: "STUB_INSPECT" }, undefined, undefined, ctx);
		assert.ok(fs.existsSync(path.join(made, "kept.txt")));
		assert.equal(registryOf().all().filter((run) => run.name === "again").at(-1)?.worktree, made);
	});
});
