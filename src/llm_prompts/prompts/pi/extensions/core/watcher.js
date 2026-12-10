// The registry, prompts, transcript delta and findings of the watchers, cheap models that read each lead turn. Keep it free of pi imports.

export const MAX_PART_CHARS = 2000;
export const MIN_CONFIDENCE = 0.7;
export const MAX_OUTPUT_TOKENS = 1000;
export const FRAMING_TOKENS = 100;
export const WATCHER_EVENT = "maintenance-watcher:call";
export const SOURCE_TIMEOUT_MS = 300;
export const MAX_SOURCE_CHARS = 2000;
export const INVALID_JSON = "the reply is not valid JSON";
/**
 * The most a watcher call can cost in USD: one input token per UTF-8 byte of the request plus FRAMING_TOKENS, and the full output, at the model's per-million-token rates. Zero without rates.
 * @param {{ input?: number, output?: number } | undefined} cost
 * @param {string[]} request the system prompt and messages
 */
export const maxCallCost = (cost, request) => {
	const tokens = FRAMING_TOKENS + request.reduce((sum, text) => sum + new TextEncoder().encode(text).length, 0);
	return (tokens * (cost?.input ?? 0) + MAX_OUTPUT_TOKENS * (cost?.output ?? 0)) / 1_000_000;
};
const WATCHED_ROLES = new Set(["user", "assistant", "toolResult"]);
/**
 * @typedef {{ name: string, label: string, scope: "lead" | "maintenance", on: boolean, model: string, budget: number, kinds: [string, string][], keys: string, meaning: string, settings: { model: string, budget: string }, sessionEntry?: string, wakes: boolean, context: string[], isolate: boolean, tools: string[], dry: boolean, skip?: string, after?: string, task?: string }} Watcher
 * A watcher: its label, where it runs, whether it is on, its `<provider>/<id>` model and USD budget, its reply keys with their note labels and meanings, its model and budget setting names, the custom type of the session entry that saves its findings, if any, whether its findings wake an idle lead, the names of the context sources it reads, and whether its call is its own, not shared with other watchers on its model.
 * A dry watcher logs each action as "would: ..." and takes none, and a turn whose delta matches its `skip` pattern is not watched.
 * A tool watcher also has the MCP tools it may call, the watcher whose findings it acts on in place of the turn's own call, and its task.
 */
/** The built-in watchers, each with its pi-context/forks.json on, model and budget keys and its config.toml table. */
const BUILT_IN = [
	{
		name: "maintenance",
		label: "Maintenance watcher",
		scope: "maintenance",
		table: "maintenance",
		forks: ["maintenanceWatcher", "watcherModel", "watcherBudgetUsd"],
		flags: {
			frustration: "the user is annoyed or repeats a correction.",
			ignored_issue: "a problem the turn raised that no later step acted on.",
			setup_problem: "a fault in the agent's tools, hooks, prompts or memory, not in the user's code.",
		},
	},
	{
		name: "memory",
		label: "Memory watcher",
		scope: "lead",
		table: "memory",
		forks: ["memoryWatcher", "memoryWatcherModel", "memoryWatcherBudgetUsd"],
		flags: { memory_candidates: "a lasting user preference or fact a later session should remember, not one the turn already wrote with mcp__memory__add_observations or mcp__memory__create_entities." },
		lists: ["memory_candidates"],
		labels: { memory_candidates: "memory candidate" },
		sessionEntry: "memory-candidates",
		wakes: false,
	},
	{
		name: "distill",
		label: "Distill watcher",
		scope: "lead",
		table: "memory",
		forks: ["memoryDistill", "memoryWatcherModel", "memoryDistillBudgetUsd"],
		settingKeys: ["watcher_model", "distill_budget_usd"],
		flags: { memory_added: 'each fact you added, as "<project>/<entity>: <the fact in a few words>".' },
		lists: ["memory_added"],
		labels: { memory_added: "memory added" },
		wakes: false,
		tools: ["mcp__memory__get_project_for_path", "mcp__memory__search_nodes", "mcp__memory__get_entity_with_relations", "mcp__memory__add_observations", "mcp__memory__create_entities"],
		after: "memory",
		task: [
			"Each memory candidate quotes a turn of the session.",
			"Find the durable fact in each: a decision with its why, a gotcha, a preference or where something lives. Skip chatter, task progress and anything the code or git history already shows.",
			"Never record secrets, credentials, tokens or personal data.",
			"Find the turn's project with get_project_for_path on its directory.",
			"Search that project and global for the entity each fact belongs to, and skip a fact memory already holds, even in other words.",
			"Add each new fact with add_observations to that entity, with provenance 'inferred'. Where no entity fits, create one with create_entities.",
		].join(" "),
	},
	{
		name: "work",
		label: "Work watcher",
		scope: "lead",
		table: "work",
		forks: ["workWatcher", "workWatcherModel", "workWatcherBudgetUsd"],
		dryKey: "workWatcherDryRun",
		flagsKey: "workWatcherFlags",
		skip: '^(assistant: )?call work .*"action":"add"',
		context: ["work-asks", "forks", "memory-tasks", "github-issues"],
		flags: {
			new_ask: "the turn starts work that has no work ask yet.",
			overlap_ask: "the turn's work overlaps an existing work ask.",
			overlap_issue: "the turn's work overlaps an open issue.",
			overlap_fork: "the turn's work overlaps a live fork.",
		},
		labels: { new_ask: "work add", overlap_ask: "work link ask", overlap_issue: "work link issue", overlap_fork: "work link fork" },
	},
];

/**
 * A watcher entry from its flags, each flag key a reply key whose note label is the key with spaces, unless `labels` names one, and whose reply is a list where `lists` names it.
 * @param {{ name: string, label: string, scope: "lead" | "maintenance", flags: Record<string, string>, lists?: string[], labels?: Record<string, string>, sessionEntry?: string, wakes?: boolean, context?: string[], isolate?: boolean, tools?: string[], skip?: string, after?: string, task?: string, dryKey?: string, flagsKey?: string }} spec
 * @param {{ on: boolean, model: string, budget: number, dry: boolean, settings: { model: string, budget: string } }} config
 * @returns {Watcher}
 */
const watcherOf = ({ flags, lists = [], labels = {}, dryKey, ...spec }, config) => ({
	wakes: true,
	context: [],
	isolate: false,
	tools: [],
	...spec,
	...config,
	kinds: Object.keys(flags).map((key) => [key, labels[key] ?? key.replaceAll("_", " ")]),
	keys: Object.keys(flags)
		.map((key) => `${JSON.stringify(key)}: ${lists.includes(key) ? "[F]" : "F"}`)
		.join(", "),
	meaning: Object.entries(flags)
		.map(([key, text]) => `${key}: ${text}`)
		.join(" "),
});

/**
 * A custom entry's tool watcher keys, none without tools.
 * @param {any} entry
 */
const toolKeys = (entry) => {
	const tools = [entry.tools ?? []].flat().filter((tool) => typeof tool === "string");
	const text = (/** @type {unknown} */ value) => (typeof value === "string" ? value : undefined);
	return tools.length ? { tools, after: text(entry.after), task: text(entry.task) } : {};
};

/** The spec with only the flags its `flagsKey` object names, labelled by its values, and no work-asks source, else the spec. @param {any} spec @param {(key: string) => unknown} read */
const onlyFlags = (spec, read) => {
	const named = spec.flagsKey ? read(spec.flagsKey) : undefined;
	if (!named || typeof named !== "object") return spec;
	return { ...spec, flags: Object.fromEntries(Object.entries(spec.flags).filter(([key]) => key in named)), labels: named, context: spec.context.filter((/** @type {string} */ each) => each !== "work-asks") };
};

/**
 * The built-in watchers, then each valid `watchers` entry of pi-context/forks.json whose name is new, from `read`, which returns a forks.json value by key.
 * @param {(key: string) => unknown} read
 * @returns {Watcher[]}
 */
export function watcherRegistry(read) {
	const builtIn = BUILT_IN.map((full) => {
		const spec = onlyFlags(full, read);
		const [on, model, budget] = spec.forks.map(read);
		const [modelKey, budgetKey] = spec.settingKeys ?? ["watcher_model", "watcher_budget_usd"];
		const settings = { model: `${spec.table}.${modelKey}`, budget: `${spec.table}.${budgetKey}` };
		return watcherOf(/** @type {any} */ (spec), { on: on === true, model: String(model ?? ""), budget: Number(budget ?? 0), dry: spec.dryKey ? read(spec.dryKey) !== false : false, settings });
	});
	const names = new Set(builtIn.map(({ name }) => name));
	const custom = [read("watchers") ?? []].flat().flatMap((/** @type {any} */ entry) => {
		const valid = typeof entry?.name === "string" && entry.flags && typeof entry.flags === "object" && Object.keys(entry.flags).length && !names.has(entry.name);
		if (!valid) return [];
		names.add(entry.name);
		const settings = { model: `watchers.${entry.name}.model`, budget: `watchers.${entry.name}.budget_usd` };
		const spec = { name: entry.name, label: String(entry.label ?? `${entry.name} watcher`), scope: entry.scope === "maintenance" ? "maintenance" : "lead", flags: entry.flags, sessionEntry: entry.sessionEntry || undefined, context: [entry.context ?? []].flat().filter((/** @type {unknown} */ each) => typeof each === "string"), isolate: entry.isolate === true, ...toolKeys(entry) };
		return [watcherOf(/** @type {any} */ (spec), { on: entry.enabled !== false, model: String(entry.model ?? ""), budget: Number(entry.budgetUsd ?? 0), dry: entry.dryRun === true, settings })];
	});
	return [...builtIn, ...custom];
}
const SOURCES = Symbol.for("pi-context.watcher-sources");
/** Shared across extension loads, as pi loads each extension with its own module cache. @type {Map<string, (delta: string) => Promise<string>>} */
const sources = ((/** @type {any} */ holder) => (holder[SOURCES] ??= new Map()))(globalThis);
/**
 * Registers a named context source, which a watcher reads by naming it in its `context`.
 * @param {string} name
 * @param {(delta: string) => Promise<string>} source returns text about the turn's delta
 */
export const registerSource = (name, source) => void sources.set(name, source);
/** The names in the watcher's `context` that no source is registered for. @param {Watcher} watcher */
export const missingSources = (watcher) => watcher.context.filter((name) => !sources.has(name));

/** The `/watcher` lines naming each context source the watcher names that is not registered. @param {Watcher} watcher */
export const sourceNotes = (watcher) => missingSources(watcher).map((name) => `- no context source registered for ${name}`);

/** One source's text for the delta, cut to MAX_SOURCE_CHARS, or empty when it fails or takes over SOURCE_TIMEOUT_MS. */
async function runSource(/** @type {(delta: string) => Promise<string>} */ source, /** @type {string} */ delta) {
	/** @type {any} */
	let timer;
	try {
		const late = new Promise((_, reject) => (timer = setTimeout(reject, SOURCE_TIMEOUT_MS)));
		return String(await Promise.race([source(delta), late]) ?? "").slice(0, MAX_SOURCE_CHARS);
	} catch {
		return "";
	} finally {
		clearTimeout(timer);
	}
}

/**
 * The "Known work" block to append to the prompt: the text of each registered source the watchers name, or empty with none. An unregistered name is skipped.
 * @param {Watcher[]} watchers
 * @param {string} delta
 */
export async function knownWork(watchers, delta) {
	const names = [...new Set(watchers.flatMap(({ context }) => context))].filter((name) => sources.has(name));
	const texts = (await Promise.all(names.map((name) => runSource(/** @type {any} */ (sources.get(name)), delta)))).filter(Boolean);
	return texts.length ? `\n\nKnown work:\n${texts.join("\n")}` : "";
}

/** The key of the call a watcher joins: its model, shared with the other watchers on it, or its name too when it is isolated. @param {Watcher} watcher */
export const groupKey = ({ model, name, isolate }) => (isolate ? `${model}\0${name}` : model);

/**
 * Asks for a group of watchers. A reply that is not valid JSON from a shared call is asked again once for each watcher alone, and a watcher whose ask gives nothing is left out. Each call comes back with its watchers, and `retried` where its reply was asked again.
 * @template {{ failure?: string }} Call
 * @param {(watchers: Watcher[]) => Promise<Call | undefined>} ask
 * @param {Watcher[]} watchers
 * @returns {Promise<{ watchers: Watcher[], call: Call, retried: boolean }[]>}
 */
export async function askGrouped(ask, watchers) {
	const call = await ask(watchers);
	if (!call) return [];
	if (call.failure !== INVALID_JSON || watchers.length < 2) return [{ watchers, call, retried: false }];
	const alone = await Promise.all(watchers.map(async (watcher) => ({ watchers: [watcher], call: await ask([watcher]), retried: false })));
	return [{ watchers, call, retried: true }, ...alone.flatMap(({ call, ...each }) => (call ? [{ ...each, call }] : []))];
}

/** @param {Watcher} watcher */
export const budgetReached = (watcher) => `${watcher.label}: ${watcher.settings.budget} is spent, so the watcher is off for this session.`;
/** @param {Watcher} watcher */
export const missingModel = (watcher) => `${watcher.label}: ${watcher.settings.model} is not set, so the watcher is off. It never uses the main model.`;
/**
 * The system prompt asking for the reply keys of these watchers.
 * @param {Watcher[]} watchers
 */
export const watcherPrompt = (watchers) =>
	[
		"You watch one turn of a coding agent's session. You see the user's message, the agent's replies, and its tool calls and results.",
		`Reply with only JSON: {${watchers.map(({ keys }) => keys).join(", ")}}, where each F is null or {"quote": "<exact text from the turn>", "confidence": <0 to 1>}.`,
		...watchers.map(({ meaning }) => meaning),
	].join("\n");

/**
 * The system prompt of a tool watcher: its task, then the reply keys of its findings.
 * @param {Watcher} watcher
 */
export const toolWatcherPrompt = ({ task, keys, meaning }) =>
	[
		"You act on the findings another watcher made about one turn of a coding agent's session, with the tools you are given.",
		...(task ? [task] : []),
		`When done, reply with only JSON: {${keys}}, where each F is null or {"quote": "<what you did>", "confidence": <0 to 1>}.`,
		meaning,
	].join("\n");

/**
 * The user message of a tool watcher: the turn's directory, the findings it acts on and the turn they came from.
 * @param {string} cwd the turn's working directory
 * @param {string[]} lines the finding lines of the watcher it runs after
 * @param {string} turn
 */
export const toolWatcherMessage = (cwd, lines, turn) => [`Directory: ${cwd}`, "Findings:", ...lines, "Turn:", turn].join("\n");

/**
 * The `pi -p` arguments of a tool watcher's child: no session, discovered resources or context files, trusted project-local files, only the watcher's tools, and the MCP extension then each of `extensions`.
 * @param {Watcher} watcher
 * @param {string} model `<provider>/<id>`
 * @param {string[]} extensions extension paths the child loads after the MCP extension, such as a provider
 * @param {string} message
 */
export const toolWatcherArgs = (watcher, model, extensions, message) => [
	"-p",
	"--no-session",
	"-ne",
	"-ns",
	"-np",
	"-nc",
	"--approve",
	"--mode",
	"json",
	"--model",
	model,
	"--tools",
	watcher.tools.join(","),
	"--system-prompt",
	toolWatcherPrompt(watcher),
	"-e",
	"builtin:mcp",
	...extensions.flatMap((extension) => ["-e", extension]),
	message,
];

/**
 * The MCP servers a tool watcher's tools name (`mcp__<server>__<tool>`), each with direct exposure, and each other user-level server turned off, as a `.pi/mcp.json` object.
 * @param {Watcher} watcher
 * @param {string[]} userServers the server names of the user's `mcp.json`
 */
export const toolWatcherMcp = ({ tools }, userServers = []) => {
	const named = new Set(tools.flatMap((tool) => /^mcp__(.+?)__/.exec(tool)?.slice(1) ?? []));
	const off = userServers.filter((server) => !named.has(server)).map((server) => [server, { enabled: false }]);
	return { mcpServers: Object.fromEntries([...off, ...[...named].map((server) => [server, { exposure: "direct" }])]) };
};

/**
 * Adds an ended assistant message's usage, turn and text to the reader's running reply.
 * @param {{ usage: any, text: string, turns: number, inFlight: boolean }} reply
 * @param {any} message
 */
function endMessage(reply, message) {
	reply.inFlight = false;
	reply.turns += 1;
	for (const key of /** @type {const} */ (["input", "output", "cacheRead", "cacheWrite", "totalTokens"])) reply.usage[key] += message.usage?.[key] ?? 0;
	for (const key of /** @type {const} */ (["input", "output", "cacheRead", "cacheWrite", "total"])) reply.usage.cost[key] += message.usage?.cost?.[key] ?? 0;
	const said = [message.content ?? []].flat().flatMap((/** @type {any} */ block) => (block?.type === "text" && block.text ? [block.text] : [])).join("");
	if (said) reply.text = said;
}

/**
 * A reader of a child's `--mode json` event lines as they arrive. `push` takes a chunk and `end` the last partial line, and each returns the running totals: the usage summed over the ended assistant messages, the last assistant text, the number of ended assistant messages, and whether an assistant message has started but not ended.
 */
export function childReplyReader() {
	const usage = { input: 0, output: 0, cacheRead: 0, cacheWrite: 0, totalTokens: 0, cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0, total: 0 } };
	const reply = { usage, text: "", turns: 0, inFlight: false };
	let tail = "";
	const take = (/** @type {string} */ line) => {
		/** @type {any} */
		let event;
		try {
			event = JSON.parse(line);
		} catch {
			return;
		}
		if (event?.message?.role !== "assistant") return;
		if (event.type === "message_start") reply.inFlight = true;
		if (event.type === "message_end") endMessage(reply, event.message);
	};
	return {
		push(/** @type {string} */ chunk) {
			const parts = (tail + chunk).split("\n");
			tail = parts.pop() ?? "";
			for (const line of parts) take(line);
			return reply;
		},
		end() {
			take(tail);
			tail = "";
			return reply;
		},
	};
}

/** @param {string} text */
const cap = (text) => (text.length > MAX_PART_CHARS ? `${text.slice(0, MAX_PART_CHARS)}...` : text);

/**
 * One transcript line for a user, assistant or tool result message, without thinking. Each text block and tool call is capped, and a tool result as a whole. Undefined for any other message or one with nothing to show.
 * @param {{ role: string, content?: unknown, toolName?: string }} message
 */
export function deltaLine(message) {
	if (!WATCHED_ROLES.has(message.role)) return undefined;
	const blocks = typeof message.content === "string" ? [{ type: "text", text: message.content }] : Array.isArray(message.content) ? message.content : [];
	const parts = blocks.flatMap((block) =>
		block.type === "text" && block.text ? [cap(block.text)] : block.type === "toolCall" ? [`call ${block.name} ${cap(JSON.stringify(block.arguments ?? {}))}`] : [],
	);
	if (!parts.length) return undefined;
	if (message.role !== "toolResult") return `${message.role}: ${parts.join("\n")}`;
	return cap(`${`result ${message.toolName ?? ""}`.trim()}: ${parts.join("\n")}`);
}

/**
 * @typedef {{ kind: string, quote: string }} Finding
 * A finding: its reply key and the quote from the turn.
 */
/**
 * The findings of each named watcher over the confidence threshold, or undefined when the reply holds no valid JSON object.
 * @param {string} reply the model's reply text
 * @param {Watcher[]} watchers
 * @returns {Record<string, Finding[]> | undefined}
 */
export function watcherFindings(reply, watchers) {
	let findings;
	try {
		findings = JSON.parse(/\{[\s\S]*\}/.exec(reply)?.[0] ?? "");
	} catch {
		return undefined;
	}
	/** @param {any} finding */
	const strong = (finding) => finding && typeof finding.quote === "string" && Number(finding.confidence) >= MIN_CONFIDENCE;
	/** @param {string} key */
	const listed = (key) => [findings?.[key]].flat().filter(strong);
	return Object.fromEntries(
		watchers.map(({ name, kinds }) => [name, kinds.flatMap(([kind]) => listed(kind).map((/** @type {{ quote: string }} */ each) => ({ kind, quote: each.quote })))]),
	);
}

/**
 * The note line formatter for a watcher's findings.
 * @param {Watcher} watcher
 */
export const findingLine = (watcher) => (/** @type {Finding} */ { kind, quote }) => `- ${watcher.dry ? "would: " : ""}${new Map(watcher.kinds).get(kind)}: ${JSON.stringify(quote)}`;
/** Whether the watcher skips the turn, as its delta matches the watcher's `skip` pattern. @param {Watcher} watcher @param {string} turn */
export const skipsTurn = ({ skip }, turn) => !!skip && new RegExp(skip, "m").test(turn);

/**
 * The note text for the watchers' lines, or undefined with none.
 * @param {string[]} lines
 */
export const watcherNote = (lines) =>
	lines.length
		? ["Watcher: a cheap model flagged these in recent turns:", ...lines, "MUST check each one. Fix a real problem or track it. A memory candidate is a suggestion: write it only after the memory rules' search."].join("\n")
		: undefined;
export const STATE_ENTRY = "watcher-state";
export const RECENT_FINDINGS = 10;

/** @typedef {{ spent: number, calls: number, recent: string[], exhausted: boolean, missingNoted: boolean }} WatcherState */

/** @returns {WatcherState} */
export const freshState = () => ({ spent: 0, calls: 0, recent: [], exhausted: false, missingNoted: false });

/**
 * Each watcher's state from the last watcher-state entry of the branch, with a fresh missing-model note, or none without one.
 * @param {{ type: string, customType?: string, data?: unknown }[]} branch
 * @returns {Record<string, WatcherState>}
 */
export function savedStates(branch) {
	const saved = branch.filter((entry) => entry.type === "custom" && entry.customType === STATE_ENTRY).at(-1)?.data;
	if (!saved || typeof saved !== "object") return {};
	return Object.fromEntries(
		Object.entries(saved).map(([name, /** @type {any} */ each]) => [
			name,
			{ ...freshState(), spent: Number(each?.spent) || 0, calls: Number(each?.calls) || 0, recent: Array.isArray(each?.recent) ? each.recent.map(String) : [], exhausted: each?.exhausted === true },
		]),
	);
}

/** The `index`th of `count` even shares of `value`, each cut by `part`, the last taking the remainder so the shares sum to `value`.
 * @param {number} value
 * @param {number} index
 * @param {number} count
 */
export const shareOf = (value, index, count, part = (/** @type {number} */ each) => each) => (index < count - 1 ? part(value / count) : value - part(value / count) * (count - 1));

/**
 * A watcher's status word for `/watcher`.
 * @param {Watcher} watcher
 * @param {boolean} exhausted
 * @param {boolean} watching
 * @param {string | undefined} problem
 */
export const watcherStatus = ({ dry }, exhausted, watching, problem) =>
	exhausted ? "budget spent" : !watching ? "off" : problem ? `blocked, ${problem}` : dry ? "on (dry run)" : "on";
