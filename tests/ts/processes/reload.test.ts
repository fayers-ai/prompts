import assert from "node:assert/strict";
import { test } from "node:test";
import { loadExtension } from "../helpers.ts";

/** A bus that hands the payload to the handlers as is, so a `reply` function reaches them as it does in pi. */
function makeBus() {
	const listeners: Record<string, ((payload: any) => void)[]> = {};
	return {
		on: (event: string, handler: (payload: any) => void) => {
			(listeners[event] ??= []).push(handler);
			return () => {};
		},
		emit: (event: string, payload?: unknown) => void listeners[event]?.forEach((handler) => handler(payload)),
	};
}

const watcher = {
	id: "p1",
	name: "ci-watch",
	command: "llm-prompts watch gh-pr 12 --until ci",
	cwd: "/work/repo",
	status: "running",
	wake: { exitAttention: { success: "turn", failure: "turn", killed: "context" }, watches: [{ pattern: "ci=", mode: "literal", stream: "both", repeat: false, on: "turn", fired: false }] },
};
const finished = { id: "p2", name: "done", command: "true", cwd: "/work/repo", status: "exited" };

/** Loads the extension with a bus that answers `processes:request:list` from `live`, as pi-processes does. */
async function setup(live: { status: string }[]) {
	const events = makeBus();
	const bus = { answering: true };
	events.on("processes:request:list", ({ reply }) => bus.answering && reply(structuredClone(live)));
	const ext = await loadExtension("processes/index", { pi: { events } as never });
	return { ext, events, live, bus };
}

const branchOf = (ext: Awaited<ReturnType<typeof setup>>["ext"]) => ({ sessionManager: { getBranch: () => ext.pi.appended.map(([customType, data]) => ({ type: "custom", customType, data })) } });

test("a reload records the live processes and the next session asks the model to restart them with their watches", async () => {
	const { ext, events, bus } = await setup([watcher, finished]);
	events.emit("processes:started", { id: "p1" });
	bus.answering = false;
	await ext.fire("session_shutdown", { type: "session_shutdown", reason: "reload" });
	const [[type, data]] = ext.pi.appended;
	assert.equal(type, "processes-reload");
	assert.deepEqual((data as any).processes.map((p: any) => p.name), ["ci-watch"]);

	const next = await loadExtension("processes/index", { pi: { events: makeBus() } as never, ctx: branchOf(ext) as never });
	await next.fire("session_start", { type: "session_start", reason: "reload" }, next.makeCtx(branchOf(ext) as never));
	const [[message, options]] = next.pi.sentMessages as [[{ customType: string; content: string }, { triggerTurn: boolean }]];
	assert.equal(message.customType, "processes-reload");
	assert.match(message.content, /ci-watch/);
	assert.match(message.content, /llm-prompts watch gh-pr 12 --until ci/);
	assert.match(message.content, /\/work\/repo/);
	assert.match(message.content, /"onSuccess":"turn"/);
	assert.match(message.content, /"pattern":"ci="/);
	assert.equal(options.triggerTurn, true);
});

test("a reload records no process once the last one ended", async () => {
	const { ext, events, live } = await setup([{ ...watcher }]);
	events.emit("processes:started", { id: "p1" });
	live[0].status = "exited";
	events.emit("processes:ended", { id: "p1" });
	await ext.fire("session_shutdown", { type: "session_shutdown", reason: "reload" });
	assert.deepEqual(ext.pi.appended, [["processes-reload", { processes: [] }]]);
});

test("a session that quits or has no live process sends no restart message", async () => {
	const { ext } = await setup([watcher]);
	await ext.fire("session_shutdown", { type: "session_shutdown", reason: "quit" });
	assert.deepEqual(ext.pi.appended, []);

	const none = await setup([finished]);
	await none.ext.fire("session_shutdown", { type: "session_shutdown", reason: "reload" });
	await none.ext.fire("session_start", { type: "session_start", reason: "reload" }, none.ext.makeCtx(branchOf(none.ext) as never));
	assert.deepEqual(none.ext.pi.sentMessages, []);
});

test("a reload finds the restart entry through the cached branch, without a full getBranch walk", async () => {
	const { ext } = await setup([watcher]);
	const entry = { id: "e1", parentId: null, type: "custom", customType: "processes-reload", data: { processes: [{ name: "ci-watch", command: "x", cwd: "/w" }] } };
	const manager = { getSessionId: () => "s", getLeafId: () => "e1", getEntryCount: () => 1, getEntry: (id: string) => (id === "e1" ? entry : undefined), getBranch: () => { throw new Error("getBranch walked"); } };
	await ext.fire("session_start", { type: "session_start", reason: "reload" }, ext.makeCtx({ sessionManager: manager } as never));
	assert.equal(ext.pi.sentMessages.length, 1);
});
