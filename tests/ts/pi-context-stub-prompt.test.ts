import assert from "node:assert/strict";
import fs from "node:fs";
import http from "node:http";
import path from "node:path";
import { afterAll, beforeAll, test } from "vitest";
import { tempDir } from "./helpers.ts";
import { describeMain } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/bridge.ts";
import { coldArgs } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/forks/cold/skills.ts";
import { copySession, rehomeSession } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/fork.ts";
import { COLD_CARD, declaredRole, ROLES } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/roles.ts";
import { sessionFileOf } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/registry.ts";
import { RpcChild } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/runner.ts";

const ROOT = path.resolve(import.meta.dirname, "../..");
const PI = path.join(ROOT, "node_modules/.bin/pi");
const EXTENSION = path.join(ROOT, "src/llm_prompts/prompts/pi/extensions/pi-context/index.ts");

type Request = { messages: { role: string; content: unknown }[]; tools?: unknown };
const requests: Request[] = [];
const server = http.createServer((request, response) => {
	let body = "";
	request.on("data", (chunk) => (body += chunk));
	request.on("end", () => {
		requests.push(JSON.parse(body));
		response.writeHead(400, { "content-type": "application/json" }).end(JSON.stringify({ error: { message: "stop" } }));
	});
});
beforeAll(() => new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve)));
afterAll(() => server.close());

const prefixOf = ({ messages, tools }: Request) => ({ system: messages.filter(({ role }) => role === "system" || role === "developer"), tools });

/** A temp agent dir on the stub provider, and a runner that starts a cold reader on `files` in `cwd` and sends it one message. */
function coldHarness() {
	const work = fs.realpathSync(tempDir("stub-prompt"));
	const agentDir = path.join(work, "agent");
	fs.mkdirSync(agentDir);
	fs.writeFileSync(path.join(agentDir, "AGENTS.md"), "main rules");
	fs.writeFileSync(path.join(agentDir, "AGENTS.delegate.md"), "delegate rules");
	fs.writeFileSync(path.join(agentDir, "AGENTS.reader.md"), "reader rules");
	const { port } = server.address() as { port: number };
	fs.writeFileSync(path.join(agentDir, "models.json"), JSON.stringify({ providers: { stub: { baseUrl: `http://127.0.0.1:${port}/v1`, apiKey: "x", api: "openai-completions", models: [{ id: "m" }] } } }));
	const cwd = path.join(work, "cwd");
	fs.mkdirSync(cwd);
	const run = async (files: string, session: string | undefined, message: string, at = cwd, role: typeof ROLES.reader = ROLES.reader) => {
		fs.mkdirSync(files, { recursive: true });
		fs.writeFileSync(path.join(files, "card.md"), COLD_CARD);
		const handshake = path.join(files, "handshake.json");
		if (!fs.existsSync(handshake)) fs.writeFileSync(handshake, handshakeOf(role, work));
		const child = RpcChild.start({
			command: [PI],
			cwd: at,
			args: [...coldArgs(role, { model: "stub/m", sessionDir: path.join(files, "session"), cardFile: path.join(files, "card.md"), skillsDir: path.join(agentDir, "skills"), session }), "-e", EXTENSION],
			env: { ...process.env, PI_CODING_AGENT_DIR: agentDir, PI_CONTEXT_CHILD: handshake, PI_CONTEXT_ROLE: role.name, PI_CONTEXT_GATED: "1", PI_SKIP_VERSION_CHECK: "1", PI_OFFLINE: "1" },
		});
		try { await child.prompt(message); } finally { await child.close(); }
	};
	return { work, agentDir, cwd, run };
}

test("a stub and a child that continues its session send the same system prompt and tools, also when the agent dir gains an entry between them", { timeout: 120_000 }, async () => {
	requests.length = 0;
	const { work, agentDir, run } = coldHarness();
	const stubFiles = path.join(work, "stub");
	await run(stubFiles, undefined, "shared text");
	fs.mkdirSync(path.join(agentDir, "sessions", "pi-context"), { recursive: true });
	fs.writeFileSync(path.join(agentDir, "sessions", "pi-context", "stub.jsonl"), "");
	const childFiles = path.join(work, "child");
	copySession(stubFiles, childFiles, true);
	assert.ok(fs.existsSync(path.join(childFiles, "stub-prefix.json")));
	await run(childFiles, sessionFileOf(childFiles, true), "Task: go");

	assert.equal(requests.length, 2);
	assert.match(JSON.stringify(prefixOf(requests[0])), /reader rules[\s\S]*"reply"/);
	assert.deepEqual(prefixOf(requests[1]), prefixOf(requests[0]));
});

test("a child continues a stub's session in its own directory after the stub's directory is removed", { timeout: 120_000 }, async () => {
	requests.length = 0;
	const { work, cwd, run } = coldHarness();
	const stubDir = path.join(work, "stub-worktree");
	fs.mkdirSync(stubDir);
	const stubFiles = path.join(work, "stub");
	await run(stubFiles, undefined, "shared text", stubDir);
	fs.rmSync(stubDir, { recursive: true });
	const childFiles = path.join(work, "child");
	copySession(stubFiles, childFiles, true);
	const session = sessionFileOf(childFiles, true)!;
	rehomeSession(session, cwd);
	assert.equal(JSON.parse(fs.readFileSync(session, "utf8").split("\n")[0]).cwd, cwd);
	await run(childFiles, session, "Task: go");

	assert.equal(requests.length, 2);
});

/** The handshake runDelegate writes for `role`: the bridge description it cuts with the declared role. */
const handshakeOf = (role: typeof ROLES.reader, work: string) => JSON.stringify({ role: role.name, bridge: { ...describeMain(mainPi, mainCtx, declaredRole(role)), socket: path.join(work, "unused.sock") } });
const names = ["reply", "read", "bash", "edit", "write", "mcp__docs__search", "mcp__docs__write_page"];
const mainPi = { getAllTools: () => names.map((name) => ({ name, description: name, parameters: {}, exposure: "visible" })), getActiveTools: () => names } as never;
const mainCtx = { tools: [], getSystemPrompt: () => "" } as never;

test("a cold writer in a linked worktree names its context files by their main checkout path, so it sends the system prompt a worker there sends", { timeout: 120_000 }, async () => {
	requests.length = 0;
	const { work, run } = coldHarness();
	const [repo, worktree] = ["repo", "worktree"].map((name) => path.join(work, name));
	for (const dir of [repo, worktree]) {
		fs.mkdirSync(dir);
		fs.writeFileSync(path.join(dir, "AGENTS.md"), "repo rules");
	}
	fs.mkdirSync(path.join(repo, ".git", "worktrees", "w"), { recursive: true });
	fs.writeFileSync(path.join(repo, ".git", "worktrees", "w", "commondir"), "../..\n");
	fs.writeFileSync(path.join(worktree, ".git"), `gitdir: ${path.join(repo, ".git", "worktrees", "w")}\n`);
	await run(path.join(work, "in-repo"), undefined, "Task: go", repo, ROLES.writer);
	await run(path.join(work, "in-worktree"), undefined, "Task: go", worktree, ROLES.writer);

	assert.equal(requests.length, 2);
	const [inRepo, inWorktree] = requests.map((request) => JSON.stringify(prefixOf(request)).split("<cwd>")[0]);
	assert.ok(inWorktree.includes(`path=\\"${path.join(repo, "AGENTS.md")}`));
	assert.equal(inWorktree, inRepo);
	assert.ok(JSON.stringify(requests[1].messages).includes(`Use each context file your system prompt names under ${repo} at the same path under ${worktree}.`));
});

test("a cold member continuing a stub a team built in its own worktree is told its own checkout paths", { timeout: 120_000 }, async () => {
	requests.length = 0;
	const { work, run } = coldHarness();
	const repo = path.join(work, "repo");
	const [team, member] = ["team", "member"].map((name) => path.join(work, name));
	for (const dir of [repo, team, member]) fs.mkdirSync(dir);
	for (const [dir, name] of [[team, "t"], [member, "m"]]) {
		fs.mkdirSync(path.join(repo, ".git", "worktrees", name), { recursive: true });
		fs.writeFileSync(path.join(repo, ".git", "worktrees", name, "commondir"), "../..\n");
		fs.writeFileSync(path.join(dir, ".git"), `gitdir: ${path.join(repo, ".git", "worktrees", name)}\n`);
		fs.writeFileSync(path.join(dir, "AGENTS.md"), "repo rules");
	}
	const stubFiles = path.join(work, "stub");
	await run(stubFiles, undefined, "shared text", team);
	const childFiles = path.join(work, "child");
	copySession(stubFiles, childFiles, true);
	const session = sessionFileOf(childFiles, true)!;
	rehomeSession(session, member);
	await run(childFiles, session, "Task: go", member);

	assert.equal(requests.length, 2);
	const told = JSON.stringify(requests[1].messages).match(/at the same path under [^.]*\./g);
	assert.equal(told?.at(-1), `at the same path under ${member}.`);
});

test("a cold member in the main checkout continuing a stub built in a linked worktree is told to use its context files where its system prompt names them", { timeout: 120_000 }, async () => {
	requests.length = 0;
	const { work, run } = coldHarness();
	const [repo, worktree] = ["repo", "worktree"].map((name) => path.join(work, name));
	for (const dir of [repo, worktree]) {
		fs.mkdirSync(dir);
		fs.writeFileSync(path.join(dir, "AGENTS.md"), "repo rules");
	}
	fs.mkdirSync(path.join(repo, ".git", "worktrees", "w"), { recursive: true });
	fs.writeFileSync(path.join(repo, ".git", "worktrees", "w", "commondir"), "../..\n");
	fs.writeFileSync(path.join(worktree, ".git"), `gitdir: ${path.join(repo, ".git", "worktrees", "w")}\n`);
	const stubFiles = path.join(work, "stub");
	await run(stubFiles, undefined, "shared text", worktree);
	const childFiles = path.join(work, "child");
	copySession(stubFiles, childFiles, true);
	const session = sessionFileOf(childFiles, true)!;
	rehomeSession(session, repo);
	await run(childFiles, session, "Task: go", repo);

	assert.equal(requests.length, 2);
	const sent = JSON.stringify(requests[1].messages);
	assert.ok(sent.lastIndexOf("Use each context file at the path your system prompt names.") > sent.lastIndexOf("at the same path under"));
});

test("a cold worker without an agent type lists the skills main loads", { timeout: 120_000 }, async () => {
	requests.length = 0;
	const { work, agentDir, run } = coldHarness();
	fs.mkdirSync(path.join(agentDir, "skills", "alpha"), { recursive: true });
	fs.writeFileSync(path.join(agentDir, "skills", "alpha", "SKILL.md"), "---\nname: alpha\ndescription: The alpha skill.\n---\n\nAlpha.\n");
	await run(path.join(work, "reader"), undefined, "Task: go");

	assert.equal(requests.length, 1);
	assert.match(JSON.stringify(prefixOf(requests[0])), /The alpha skill\./);
});

test("a cold worker leaves out the skills flagged main_only", { timeout: 120_000 }, async () => {
	requests.length = 0;
	const { work, agentDir, run } = coldHarness();
	for (const [name, metadata] of [["alpha", ""], ["beta", "metadata:\n  main_only: true\n"]]) {
		fs.mkdirSync(path.join(agentDir, "skills", name), { recursive: true });
		fs.writeFileSync(path.join(agentDir, "skills", name, "SKILL.md"), `---\nname: ${name}\ndescription: The ${name} skill.\n${metadata}---\n\nBody.\n`);
	}
	await run(path.join(work, "reader"), undefined, "Task: go");

	assert.equal(requests.length, 1);
	const sent = JSON.stringify(prefixOf(requests[0]));
	assert.match(sent, /The alpha skill\./);
	assert.doesNotMatch(sent, /The beta skill\./);
});

test("a cold reader and a cold writer copied from one stub send the same system prompt and tools", { timeout: 120_000 }, async () => {
	requests.length = 0;
	const { work, run } = coldHarness();
	const stubFiles = path.join(work, "stub");
	await run(stubFiles, undefined, "shared text");
	const stubPrefix = JSON.parse(fs.readFileSync(path.join(stubFiles, "stub-prefix.json"), "utf8"));
	const sent = [];
	for (const role of [ROLES.reader, ROLES.writer]) {
		const files = path.join(work, role.name);
		copySession(stubFiles, files, true);
		fs.writeFileSync(path.join(files, "handshake.json"), handshakeOf(role, work));
		await run(files, sessionFileOf(files, true), "Task: go", undefined, role);
		sent.push(prefixOf(requests.at(-1)!));
	}
	assert.equal(requests.length, 3);
	assert.deepEqual(sent[1], sent[0]);
	assert.deepEqual(sent[0].tools, stubPrefix.tools);
});
