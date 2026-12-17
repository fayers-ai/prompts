import assert from "node:assert/strict";
import { afterEach, beforeEach, test, vi } from "vitest";
import { type LoadedExtension, loadExtension, useEnv } from "./helpers.ts";
import { HERDR_ENTER_DELAY_MS, QUIET_MS } from "../../src/llm_prompts/prompts/pi/extensions/llm-prompts/herdr-prompt-queue.ts";

const PASTE = /^\x1b\[200~([\s\S]*)\x1b\[201~$/;
const paste = (text: string) => `\x1b[200~${text}\x1b[201~`;
const flush = () => new Promise((done) => setImmediate(done));
/** Sends a paste, then Enter after the delay `herdr agent prompt` uses. Returns whether the Enter was consumed. */
const herdrPrompt = (text: string) => (key(paste(text)), vi.advanceTimersByTime(HERDR_ENTER_DELAY_MS), key("\r"));

let inputs: Set<(data: string) => { consume?: boolean } | undefined>;
let editor: string;
let cursor: number | undefined;
let dialog: string;
let dialogFocused: boolean;
let idle: boolean;
let ext: LoadedExtension;

const lastStatus = () => ext.ctx.statuses.at(-1)?.[1];

/** Sends terminal input through the listeners, then to the focused component as pi does. Returns whether a listener consumed it. */
function key(data: string): boolean {
	if ([...inputs].some((handler) => Boolean(handler(data)?.consume))) return true;
	const text = PASTE.exec(data)?.[1];
	if (text !== undefined) {
		if (dialogFocused) dialog += text;
		else {
			const at = cursor ?? editor.length;
			editor = editor.slice(0, at) + text + editor.slice(at);
		}
	}
	return false;
}

async function start() {
	ext = await loadExtension("llm-prompts/herdr-prompt-queue", {
		ctx: {
			isIdle: () => idle,
			ui: {
				notify: (message: string, level?: string) => ext.ctx.notices.push([message, level]),
				setStatus: (statusKey: string, text?: string) => ext.ctx.statuses.push([statusKey, text]),
				onTerminalInput: (handler: any) => (inputs.add(handler), () => inputs.delete(handler)),
				getEditorText: () => editor,
				setEditorText: (text: string) => void (editor = text),
			},
		},
	});
	await ext.fire("session_start");
}

const queueWhileIdle = async () => {
	idle = true;
	await start();
	herdrPrompt("from herdr");
};

useEnv({ HERDR_ENV: "1", HC_TERMINAL_ID: undefined });
beforeEach(() => {
	vi.useFakeTimers({ toFake: ["Date", "setTimeout", "clearTimeout"] });
	inputs = new Set();
	editor = "draft";
	cursor = undefined;
	dialog = "";
	dialogFocused = false;
	idle = false;
});
afterEach(() => vi.useRealTimers());

test("a paste then Enter while streaming is queued as a follow-up and the draft is restored", async () => {
	await start();
	assert.equal(herdrPrompt("from herdr"), true);
	assert.deepEqual(ext.pi.sent, [["from herdr", { deliverAs: "followUp" }]]);
	assert.equal(editor, "draft");
});

test("a paste at a cursor inside the draft is queued and the draft is restored", async () => {
	cursor = 2;
	await start();
	assert.equal(herdrPrompt("from herdr"), true);
	assert.deepEqual(ext.pi.sent, [["from herdr", { deliverAs: "followUp" }]]);
	assert.equal(editor, "draft");
});

test("while idle the prompt waits for the next agent run and follows it", async () => {
	await queueWhileIdle();
	assert.equal(editor, "draft");
	assert.deepEqual(ext.pi.sent, []);
	await ext.fire("agent_start");
	assert.deepEqual(ext.pi.sent, [["from herdr", { deliverAs: "followUp" }]]);
});

test("while idle the prompt is sent once the user pauses typing and the draft stays", async () => {
	await queueWhileIdle();
	vi.advanceTimersByTime(QUIET_MS - 1);
	key("x");
	vi.advanceTimersByTime(QUIET_MS - 1);
	assert.deepEqual(ext.pi.sent, []);
	vi.advanceTimersByTime(1);
	assert.deepEqual(ext.pi.sent, [["from herdr", { deliverAs: "followUp" }]]);
	assert.equal(editor, "draft");
});

test("a prompt still queued when the agent settles is sent after a quiet period", async () => {
	await queueWhileIdle();
	idle = false;
	vi.advanceTimersByTime(QUIET_MS);
	idle = true;
	await ext.fire("agent_settled", { aborted: false });
	vi.advanceTimersByTime(QUIET_MS);
	assert.deepEqual(ext.pi.sent, [["from herdr", { deliverAs: "followUp" }]]);
});

test("a prompt queued during idle compaction is sent after a quiet period once compaction ends", async () => {
	idle = true;
	await start();
	await ext.fire("session_before_compact", { reason: "threshold" });
	herdrPrompt("from herdr");
	vi.advanceTimersByTime(QUIET_MS);
	assert.deepEqual(ext.pi.sent, []);
	await ext.fire("session_compact", { reason: "threshold" });
	await flush();
	vi.advanceTimersByTime(QUIET_MS);
	assert.deepEqual(ext.pi.sent, [["from herdr", { deliverAs: "followUp" }]]);
});

test("shutdown before the quiet period ends sends nothing later", async () => {
	await queueWhileIdle();
	await ext.fire("session_shutdown");
	vi.advanceTimersByTime(QUIET_MS);
	assert.equal(editor, "draft\nfrom herdr");
	assert.deepEqual(ext.pi.sent, []);
});

test("a paste followed by another key stays in the editor", async () => {
	await start();
	key(paste("mine"));
	assert.equal(key("a"), false);
	assert.equal(key("\r"), false);
	assert.equal(editor, "draftmine");
	assert.deepEqual(ext.pi.sent, []);
});

test("an Enter after the window passes through", async () => {
	await start();
	key(paste("mine"));
	vi.advanceTimersByTime(HERDR_ENTER_DELAY_MS + 201);
	assert.equal(key("\r"), false);
	assert.equal(editor, "draftmine");
	assert.deepEqual(ext.pi.sent, []);
});

test("an Enter right after a paste, before Herdr's delay, submits the paste with the draft", async () => {
	await start();
	key(paste(" https://example.com/pull/1"));
	assert.equal(key("\r"), false);
	assert.equal(editor, "draft https://example.com/pull/1");
	assert.deepEqual(ext.pi.sent, []);
});

test("a paste into a focused dialog reaches the dialog and its Enter passes through", async () => {
	await start();
	dialogFocused = true;
	key(paste("answer"));
	assert.equal(key("\r"), false);
	assert.equal(dialog, "answer");
	assert.equal(editor, "draft");
	assert.deepEqual(ext.pi.sent, []);
});

test("a paste into an empty editor is not queued", async () => {
	editor = "";
	await start();
	key(paste("anything"));
	assert.equal(key("\r"), false);
});

test("nothing is watched outside Herdr", async () => {
	delete process.env.HERDR_ENV;
	await start();
	assert.equal(inputs.size, 0);
});

test("in a herdr-core terminal an hc send, whose Enter comes 200ms after the paste, is queued", async () => {
	delete process.env.HERDR_ENV;
	process.env.HC_TERMINAL_ID = "t1";
	await start();
	const message = '<hc from="t1 lead" reach="hc send t1 when done or stuck">from hc</hc>';
	key(paste(message));
	vi.advanceTimersByTime(200);
	assert.equal(key("\r"), true);
	assert.deepEqual(ext.pi.sent, [[message, { deliverAs: "followUp" }]]);
	assert.equal(editor, "draft");
});

test("in a herdr-core terminal a user paste without the hc tag stays in the draft", async () => {
	delete process.env.HERDR_ENV;
	process.env.HC_TERMINAL_ID = "t1";
	await start();
	key(paste(" pasted"));
	assert.equal(key("\r"), false);
	assert.deepEqual(ext.pi.sent, []);
	assert.equal(editor, "draft pasted");
});

test("a queued prompt shows a status line until it is sent", async () => {
	await queueWhileIdle();
	assert.match(lastStatus() ?? "", /herdr prompt queued/);
	await ext.fire("agent_start");
	assert.equal(lastStatus(), undefined);
});

test("a prompt that arrives during compaction waits until compaction ends", async () => {
	await start();
	await ext.fire("session_before_compact", { reason: "threshold" });
	herdrPrompt("from herdr");
	assert.deepEqual(ext.pi.sent, []);
	assert.match(lastStatus() ?? "", /herdr prompt queued/);
	await ext.fire("session_compact", { reason: "threshold" });
	await flush();
	assert.deepEqual(ext.pi.sent, [["from herdr", { deliverAs: "followUp" }]]);
});

test("a failed compaction also sends the waiting prompt", async () => {
	await start();
	await ext.fire("session_before_compact", { reason: "manual" });
	herdrPrompt("from herdr");
	assert.deepEqual(ext.pi.sent, []);
	await ext.fire("session_compact_failed", { reason: "manual" });
	await flush();
	assert.deepEqual(ext.pi.sent, [["from herdr", { deliverAs: "followUp" }]]);
});

test("shutdown puts a queued prompt back into the editor and names it in a notice", async () => {
	await queueWhileIdle();
	await ext.fire("session_shutdown");
	assert.equal(editor, "draft\nfrom herdr");
	assert.equal(ext.ctx.notices.length, 1);
	assert.match(ext.ctx.notices[0][0], /from herdr/);
	assert.deepEqual(ext.pi.sent, []);
	assert.equal(lastStatus(), undefined);
});

test("Shift+Enter after a paste is not taken as a herdr submit", async () => {
	await start();
	key(paste("mine"));
	assert.equal(key("\x1b[13;2u"), false);
	assert.equal(editor, "draftmine");
});
