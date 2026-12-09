import assert from "node:assert/strict";
import { join, resolve } from "node:path";
import { afterEach, test } from "node:test";
import { fauxAssistantMessage, fauxProvider, fauxText } from "@earendil-works/pi-ai";
import { createAgentSession, DefaultResourceLoader, type ExtensionAPI, type ExtensionContext, initTheme, ModelRuntime, SessionManager } from "@earendil-works/pi-coding-agent";
import { registerAfkState } from "../../../src/llm_prompts/prompts/pi/extensions/pi-context/afk-state.ts";
import { afkOn } from "../../../src/llm_prompts/prompts/pi/extensions/pi-context/background.ts";
import { branchOf } from "../../../src/llm_prompts/prompts/pi/extensions/pi-context/branch.ts";
import { registerAutoApprove } from "../../../src/llm_prompts/prompts/pi/extensions/pi-context/permission/auto-approve.ts";
import { tempDir, useEnv } from "../helpers.ts";

const PERMISSION_SYSTEM = resolve("node_modules/@gotgenes/pi-permission-system/src/index.ts");
let dir = "";
const sessions: { extensionRunner: { emit(event: object): Promise<unknown> }; dispose(): void }[] = [];
afterEach(async () => {
	for (const session of sessions.splice(0)) {
		await session.extensionRunner.emit({ type: "session_shutdown", reason: "quit" });
		session.dispose();
	}
});
useEnv(() => ((dir = tempDir("auto-approve")), { PI_CONTEXT_CHILD: undefined, PI_CODING_AGENT_DIR: dir }));

/** Runs while the popup is open in place of the toggle, when set. */
let inPopup: (() => Promise<unknown>) | undefined;
/** A UI whose `custom` dialog toggles the first item of the list it shows, the auto-approve item of the permission-system popup, then closes it. */
const popupUi = {
	...Object.fromEntries(["select", "confirm", "input", "notify", "onTerminalInput", "setStatus", "setWorkingMessage", "setWidget", "setFooter", "setHeader", "setTitle", "setEditorText", "getEditorText", "editor"].map((name) => [name, () => undefined])),
	custom: (factory: (tui: unknown, theme: unknown, keys: unknown, done: () => void) => { handleInput(data: string): void }) =>
		new Promise<void>((done) => {
			const list = factory({ requestRender: () => {} }, undefined, undefined, done);
			void (inPopup ? inPopup() : Promise.resolve(list.handleInput(" "))).then(() => done());
		}),
} as never;

/** Runs pi sessions with the real permission system and the auto-approve and AFK extensions on one session file, each `open` standing for a restart. */
async function harness() {
	const faux = fauxProvider();
	const modelRuntime = await ModelRuntime.create({ authPath: join(dir, "auth.json"), modelsPath: null, refreshOnCreate: false });
	modelRuntime.registerNativeProvider(faux.provider);
	let ui: ExtensionContext["ui"] | undefined;
	const extensionFactories = [
		(pi: ExtensionAPI) => void pi.on("session_start", (_event, ctx) => void (ui = ctx.ui)),
		(pi: ExtensionAPI) => void registerAfkState(pi, dir, (ctx) => afkOn(branchOf(ctx.sessionManager)), registerAutoApprove(pi)),
	];
	let file: string | undefined;
	const open = async (withPopup = false) => {
		const resourceLoader = new DefaultResourceLoader({ cwd: dir, agentDir: dir, noExtensions: true, noSkills: true, noPromptTemplates: true, noThemes: true, noContextFiles: true, additionalExtensionPaths: [PERMISSION_SYSTEM], extensionFactories });
		await resourceLoader.reload();
		const sessionManager = file ? SessionManager.open(file, dir) : SessionManager.create(dir, dir);
		const { session } = await createAgentSession({ cwd: dir, agentDir: dir, model: faux.getModel(), modelRuntime, resourceLoader, sessionManager });
		sessions.push(session);
		await session.bindExtensions(withPopup ? { uiContext: popupUi } : {});
		file = sessionManager.getSessionFile();
		const status = async () => {
			await session.waitForIdle();
			const notes: string[] = [];
			const notify = ui!.notify;
			ui!.notify = (text, type) => (notes.push(text), notify.call(ui, text, type));
			await session.prompt("/permission-system:auto-approve status");
			ui!.notify = notify;
			return notes.find((note) => note.startsWith("auto-approve: "));
		};
		return { session, status, run: (text: string) => session.prompt(text) };
	};
	return { faux, open };
}

test("/afk turns auto-approve on across a restart and /back turns it off", async () => {
	const pi = await harness();
	pi.faux.setResponses(Array.from({ length: 4 }, () => fauxAssistantMessage([fauxText("ok")])));
	const first = await pi.open();
	await first.run("/afk");
	await first.session.waitForIdle();
	const restarted = await pi.open();
	assert.equal(await restarted.status(), "auto-approve: own (command), forwarded (command)");
	await restarted.run("/back");
	assert.equal(await (await pi.open()).status(), "auto-approve: off");
});

test("a manual grant outside AFK survives a reload and a restart", async () => {
	const pi = await harness();
	pi.faux.setResponses([fauxAssistantMessage([fauxText("ok")])]);
	const first = await pi.open();
	await first.run("/back");
	await first.session.waitForIdle();
	await first.run("/permission-system:auto-approve on own");
	await first.run("/permission-system:auto-approve on agent reviewer");
	await first.session.reload();
	assert.equal(await first.status(), "auto-approve: own (command), agent reviewer (command)");
	assert.equal(await (await pi.open()).status(), "auto-approve: own (command), agent reviewer (command)");
});

test("auto-approve turned on from the popup survives a reload and a restart", async () => {
	initTheme();
	const pi = await harness();
	pi.faux.setResponses([fauxAssistantMessage([fauxText("ok")])]);
	const first = await pi.open(true);
	await first.run("hi");
	await first.run("/permission-system");
	await first.session.reload();
	assert.equal(await first.status(), "auto-approve: own (command), forwarded (command)");
	assert.equal(await (await pi.open()).status(), "auto-approve: own (command), forwarded (command)");
});

test("a shutdown while the popup is open keeps the popup's grant after a restart", async () => {
	initTheme();
	const pi = await harness();
	pi.faux.setResponses([fauxAssistantMessage([fauxText("ok")])]);
	const first = await pi.open(true);
	await first.run("hi");
	await first.run("/permission-system");
	inPopup = () => first.session.extensionRunner.emit({ type: "session_shutdown", reason: "quit" });
	try {
		await first.run("/permission-system");
	} finally {
		inPopup = undefined;
	}
	assert.equal(await (await pi.open()).status(), "auto-approve: own (command), forwarded (command)");
});

test("/back keeps auto-approve on when it was on before /afk, also across a restart", async () => {
	const pi = await harness();
	pi.faux.setResponses(Array.from({ length: 4 }, () => fauxAssistantMessage([fauxText("ok")])));
	const first = await pi.open();
	await first.run("/permission-system:auto-approve on");
	await first.run("/afk");
	await first.session.waitForIdle();
	const restarted = await pi.open();
	await restarted.run("/back");
	assert.equal(await restarted.status(), "auto-approve: own (command), forwarded (command)");
});
