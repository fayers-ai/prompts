// Loads a pi extension against fake pi / ctx / ui objects that record what the extension registers and does.
import "./clean-env.ts";
import fs from "node:fs";
import os from "node:os";
import { afterEach, beforeEach, vi } from "vitest";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent";

process.env.PI_CONTEXT_STATE_DIR ??= join(process.env.TMPDIR!, "pi-context");

const EXTENSIONS_DIR = join(import.meta.dirname, "../../src/llm_prompts/prompts/pi/extensions");

const tempDirs: string[] = [];
process.on("exit", () => {
	for (const dir of tempDirs) fs.rmSync(dir, { recursive: true, force: true });
});

/** Makes a temp dir that is removed when the test process exits. */
export function tempDir(prefix: string): string {
	const dir = fs.mkdtempSync(join(os.tmpdir(), `${prefix}-`));
	tempDirs.push(dir);
	return dir;
}

export type Handler = (event: any, ctx: any) => unknown;
export type Tool = { name: string; execute: (id: string, params: any, signal?: AbortSignal, onUpdate?: unknown, ctx?: any) => Promise<any> } & Record<string, any>;
export type Command = { handler: (args: string, ctx: any) => Promise<void> | void } & Record<string, any>;

export interface FakeCtx {
	cwd: string;
	hasUI: boolean;
	model?: unknown;
	/** [message, level] pairs passed to ui.notify */
	notices: [string, string | undefined][];
	/** [key, text] pairs passed to ui.setStatus */
	statuses: [string, string | undefined][];
	/** [key, content] pairs passed to ui.setWidget */
	widgets: [string, unknown][];
	/** session files passed to switchSession */
	switched: string[];
	/** argument lists passed to sendUserMessage on the replacement session */
	continued: unknown[][];
	/** argument lists passed to sendMessage on the replacement session */
	continuedMessages: unknown[][];
	[key: string]: any;
}

export interface FakePi {
	handlers: Record<string, Handler[]>;
	commands: Record<string, Command>;
	tools: Record<string, Tool>;
	/** [content, options] pairs passed to sendUserMessage */
	sent: unknown[][];
	sentMessages: unknown[][];
	/** [customType, data] pairs passed to appendEntry */
	appended: [string, unknown][];
	/** [event, payload] pairs put on the event bus */
	emitted: [string, unknown][];
	activeTools: string[];
	allTools: Record<string, any>[];
	/** slash command names reported by getCommands */
	commandNames: string[];
	/** message renderers passed to registerMessageRenderer, by customType */
	renderers: Record<string, any>;
	/** shortcuts passed to registerShortcut, by key */
	shortcuts: Record<string, { handler: (ctx: any) => unknown }>;
	/** entry renderers passed to registerEntryRenderer, by customType */
	entryRenderers: Record<string, any>;
	/** resolvers passed to registerToolRenderer */
	toolRenderers: any[];
	model?: unknown;
	thinking?: string;
	[key: string]: any;
}

export interface LoadOptions {
	/** Directory returned by getAgentDir (sets PI_CODING_AGENT_DIR). */
	agentDir?: string;
	/** Named exports to replace in a module, keyed by specifier (other exports stay real). Applies to this load only. */
	mocks?: Record<string, Record<string, unknown>>;
	/** Initial state for the fake pi. */
	pi?: Partial<FakePi>;
	/** Initial state for the default ctx. */
	ctx?: Partial<FakeCtx>;
	/** CLI flag values, as if passed on the command line. */
	flags?: Record<string, boolean | string>;
}

export interface LoadedExtension {
	pi: FakePi & ExtensionAPI;
	ctx: FakeCtx & ExtensionContext;
	module: Record<string, any>;
	handlers: FakePi["handlers"];
	commands: FakePi["commands"];
	tools: FakePi["tools"];
	/** Creates another fake ctx, with the given fields overriding the defaults. */
	makeCtx(overrides?: Partial<FakeCtx>): FakeCtx & ExtensionContext;
	/** Runs every handler for the event in order and returns the last defined result. */
	fire(event: string, payload?: unknown, ctx?: FakeCtx): Promise<any>;
	/** Runs a registered slash command. */
	runCommand(name: string, args?: string, ctx?: FakeCtx): Promise<void>;
	/** Runs a registered tool's execute. */
	callTool(name: string, params?: unknown, ctx?: FakeCtx): Promise<any>;
}

export function makeCtx(overrides: Partial<FakeCtx> = {}): FakeCtx & ExtensionContext {
	const ctx: FakeCtx = {
		cwd: "/",
		hasUI: true,
		mode: "tui",
		hasPendingMessages: () => false,
		notices: [],
		statuses: [],
		widgets: [],
		switched: [],
		continued: [],
		continuedMessages: [],
		ui: {
			notify: (message: string, level?: string) => ctx.notices.push([message, level]),
			setStatus: (key: string, text?: string) => ctx.statuses.push([key, text]),
			setWidget: (key: string, content?: unknown) => ctx.widgets.push([key, content]),
			custom: async () => undefined,
		},
		sessionManager: {
			getSessionId: () => "session-id",
			getBranch: () => [],
			buildSessionProjection: () => ({ entries: [] }),
			getSessionFile: () => join(ctx.cwd, "s.jsonl"),
			getCustomSessionDir: () => undefined,
		},
		async switchSession(path: string, options?: { withSession?: (replaced: unknown) => Promise<void> }) {
			ctx.switched.push(path);
			await options?.withSession?.({ sendUserMessage: async (...args: unknown[]) => ctx.continued.push(args), sendMessage: async (...args: unknown[]) => ctx.continuedMessages.push(args) });
			return { cancelled: false };
		},
		...overrides,
	};
	return ctx as FakeCtx & ExtensionContext;
}

function makePi(state: Partial<FakePi>, flags: Record<string, boolean | string> = {}): FakePi & ExtensionAPI {
	const pi: FakePi = {
		handlers: {},
		commands: {},
		tools: {},
		sent: [],
		sentMessages: [],
		appended: [],
		emitted: [],
		activeTools: [],
		allTools: [],
		commandNames: [],
		renderers: {},
		shortcuts: {},
		entryRenderers: {},
		toolRenderers: [],
		events: {
			emit: (event: string, payload: unknown) => pi.emitted.push([event, structuredClone(payload)]),
			on: () => () => {},
		},
		sendMessage: (...args: unknown[]) => void pi.sentMessages.push(args),
		...state,
		on: (event: string, handler: Handler) => void (pi.handlers[event] ??= []).push(handler),
		registerTool: (tool: Tool) => void (pi.tools[tool.name] = tool),
		registerCommand: (name: string, command: Command) => void (pi.commands[name] = command),
		registerShortcut: (key: string, options: any) => void (pi.shortcuts[key] = options),
		registerFlag: (name: string, { default: value }: { default?: boolean | string }) => void (name in flags || value === undefined || (flags[name] = value)),
		getFlag: (name: string) => flags[name],
		getActiveTools: () => pi.activeTools,
		getAllTools: () => pi.allTools,
		setActiveTools: (names: string[]) => void (pi.activeTools = names),
		getCommands: () => pi.commandNames.map((name) => ({ name })),
		getSessionName: () => undefined,
		getThinkingLevel: () => pi.thinking,
		setThinkingLevel: (level: string) => void (pi.thinking = level),
		setModel: async (model: unknown) => ((pi.model = model), true),
		sendUserMessage: async (...args: unknown[]) => void pi.sent.push(args),
		appendEntry: (customType: string, data: unknown) => void pi.appended.push([customType, data]),
		registerEntryRenderer: (customType: string, renderer: unknown) => void (pi.entryRenderers[customType] = renderer),
		registerToolRenderer: (resolver: unknown) => void pi.toolRenderers.push(resolver),
		registerMarkdownTransformer: (transformer: unknown, options?: unknown) => {
			const previous = pi.markdownTransformer as ((markdown: string, context: unknown) => string) | undefined;
			const next = transformer as (markdown: string, context: unknown) => string;
			pi.markdownTransformer = previous ? (markdown: string, context: unknown) => next(previous(markdown, context), context) : transformer;
			pi.markdownTransformerOptions = options;
		},
		registerMessageRenderer: (customType: string, renderer: unknown) => void (pi.renderers[customType] = renderer),
	};
	return pi as FakePi & ExtensionAPI;
}

let loads = 0;
const active = new Set<string>();

/** Loads src/llm_prompts/prompts/pi/extensions/<name>.ts and runs its default export against a fake pi. */
export async function loadExtension(name: string, options: LoadOptions = {}): Promise<LoadedExtension> {
	if (options.agentDir) process.env.PI_CODING_AGENT_DIR = options.agentDir;
	for (const [specifier, exports] of Object.entries(options.mocks ?? {})) {
		if (active.delete(specifier)) vi.doUnmock(specifier);
		const { default: realDefault, ...real } = await vi.importActual<Record<string, any>>(specifier);
		vi.doMock(specifier, () => ({ ...real, ...exports, default: { ...realDefault, ...exports } }));
		active.add(specifier);
	}
	const module = await import(`${pathToFileURL(join(EXTENSIONS_DIR, `${name}.ts`))}?load=${loads++}`);
	const pi = makePi(options.pi ?? {}, { ...options.flags });
	await module.default(pi);
	const ctx = makeCtx(options.ctx);
	return {
		pi,
		ctx,
		module,
		handlers: pi.handlers,
		commands: pi.commands,
		tools: pi.tools,
		makeCtx,
		async fire(event, payload = {}, using = ctx) {
			let result: unknown;
			for (const handler of pi.handlers[event] ?? []) {
				result = (await handler(payload, using)) ?? result;
				if (event === "before_provider_request" && result) payload = { ...(payload as object), payload: result };
			}
			return result;
		},
		runCommand: async (command, args = "", using = ctx) => void (await pi.commands[command].handler(args, using)),
		callTool: (tool, params = {}, using = ctx) => pi.tools[tool].execute("call-id", params, undefined, undefined, using),
	};
}

/** Restores the mocked modules; call from an `after` hook. */
export function restoreMocks(): void {
	for (const specifier of active) vi.doUnmock(specifier);
	active.clear();
}

type EnvVars = Record<string, string | undefined>;

function applyEnv(vars: EnvVars): EnvVars {
	const previous: EnvVars = {};
	for (const [key, value] of Object.entries(vars)) {
		previous[key] = process.env[key];
		if (value === undefined) delete process.env[key];
		else process.env[key] = value;
	}
	return previous;
}

/** Sets the environment variables before each test and restores them after each test. */
export function useEnv(vars: EnvVars | (() => EnvVars)): void {
	let previous: EnvVars = {};
	beforeEach(() => void (previous = applyEnv(typeof vars === "function" ? vars() : vars)));
	afterEach(() => void applyEnv(previous));
}
