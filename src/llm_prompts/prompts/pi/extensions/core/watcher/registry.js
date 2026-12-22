// The watcher registry: the built-in watchers and the custom ones of pi-context/forks.json, the call each joins and the turns each skips. Keep it free of pi imports.

/**
 * @typedef {{ name: string, label: string, scope: "lead" | "maintenance", on: boolean, model: string, budget: number, kinds: [string, string][], keys: string, meaning: string, settings: { model: string, budget: string }, sessionEntry?: string, wakes: boolean, context: string[], isolate: boolean, tools: string[], actions: string[], dry: boolean, trigger: "turn" | "user_message", skip?: string, after?: string, task?: string, afkQuiet?: boolean, run?: number, act?: string, actOn?: string[], userQuotes?: boolean, followUpOnly?: string[] }} Watcher
 * A watcher: its label, where it runs, whether it is on, its `<provider>/<id>` model and USD budget, its reply keys with their note labels and meanings, its model and budget setting names, the custom type of the session entry that saves its findings, if any, whether its findings wake an idle lead, the names of the context sources it reads, and whether its call is its own, not shared with other watchers on its model.
 * An `afkQuiet` watcher is not watching while its session is AFK, and a watcher with a `run` is asked only once that many user turns passed since its session start or its last finding.
 * A dry watcher logs each action as "would: ..." and takes none, and a turn whose delta matches its `skip` pattern is not watched.
 * An action watcher checks each call of its `actions` tools before it runs, in place of the turn's delta.
 * Its `act` line follows its findings, or only a finding of an `actOn` kind where it names kinds.
 * Its `trigger` is "turn" to watch each turn's delta at its end, or "user_message" to watch each user message as it arrives.
 * A tool watcher also has the MCP tools it may call, the watcher whose findings it acts on in place of the turn's own call, and its task.
 */
/** The built-in watchers, each with its pi-context/forks.json on, model and budget keys and its config.toml table. */
const BUILT_IN = [
	{
		name: "maintenance",
		label: "Maintenance watcher",
		scope: "maintenance",
		table: "maintenance",
		context: ["turn-waste"],
		forks: ["maintenanceWatcher", "watcherModel", "watcherBudgetUsd"],
		flags: {
			ignored_issue: "a problem the turn raised that no later step acted on.",
			setup_problem: "a fault in the agent's tools, hooks, prompts or memory, not in the user's code.",
			wasted_call: "a tool call that repeated an earlier call, or split one result across calls (a next slice, offset or page), where one call would have done.",
			reread: "output the agent fetched again although it was already in context.",
			wide_read: "a read, search or output far wider than the step used, such as a whole file or log where a pattern or range would do.",
			serial_calls: "independent calls run one after another that one batched call or script could have run together.",
			slow_step: "a step that took much longer than it needed, such as a full test suite while iterating, a repeated build, or a wait that a watch or background process would have covered.",
			unfixed_review: "a pull request the turn merged, queued for auto-merge or marked ready while a review finding or failed check shown in a tool result was neither fixed nor answered.",
			user_complaint: "the user complains about the agent's work or setup, or says a watcher, rule or hook should have caught something.",
			unmet_order: "an order in a user message that the turn's steps carried out for none or only some of the items it covers.",
		},
		act: "A user complaint or unmet order flag: MUST create a `task/` entity for it, search the owning repo's issues for a duplicate and file one where none exists.",
		actOn: ["user_complaint", "unmet_order"],
	},
	{
		name: "frustration",
		label: "Frustration watcher",
		scope: "lead",
		table: "frustration",
		forks: ["frustrationWatcher", "frustrationWatcherModel", "frustrationWatcherBudgetUsd"],
		flags: { frustration: "the user is annoyed or repeats a correction." },
		trigger: "user_message",
		act: "A frustration flag: MUST stop, re-read the user's latest ask, then change course or track a fix.",
	},
	{
		name: "memory",
		label: "Memory watcher",
		scope: "lead",
		table: "memory",
		forks: ["memoryWatcher", "memoryWatcherModel", "memoryWatcherBudgetUsd"],
		flags: {
			memory_candidates: "a lasting user preference or fact a later session should remember, not one the turn already wrote with mcp__memory__add_observations or mcp__memory__create_entities.",
			new_work: "a new piece of work the user asked for in this turn, quoted as the user's goal, not a step of work already under way.",
		},
		lists: ["memory_candidates", "new_work"],
		labels: { memory_candidates: "memory candidate", new_work: "new work" },
		sessionEntry: "memory-candidates",
		followUpOnly: ["new_work"],
		wakes: false,
	},
	{
		name: "distill",
		label: "Distill watcher",
		scope: "lead",
		table: "memory",
		forks: ["memoryDistill", "memoryWatcherModel", "memoryDistillBudgetUsd"],
		settingKeys: ["watcher_model", "distill_budget_usd"],
		flags: { memory_added: 'each fact or task you added, as "<project>/<entity>: <the fact in a few words>".' },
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
			"Add each new fact with add_observations to that entity, with provenance 'user' for what the user said, asked or decided, else 'inferred'. Where no entity fits, create one with create_entities.",
			"For each new work item, search for a task/ entity of the same goal and skip it if one exists.",
			"Else create a task/ entity with create_entities, with status 'planned' and its first observation the user's goal in a few words, with provenance 'user'.",
			"Pass its `implements` relation to the feature/ entity it changes inline in that call. Where that feature/ is missing, create it in the same call with its `part-of` relation to the project/ entity inline.",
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
		skip: String.raw`^(assistant: )?call (work .*"action":"(add|link)"|codemode .*tools\.work\(\{[^}]*\baction\\?["']?\s*:\s*\\?["'](add|link)\\?["'])`,
		userQuotes: true,
		context: ["work-asks", "forks", "memory-tasks", "github-issues", "tracked-projects"],
		flags: {
			new_ask: "the turn starts work that has no work ask yet.",
			overlap_ask: "the turn's work overlaps an existing work ask.",
			overlap_issue: "the turn's work overlaps an open issue.",
			overlap_fork: "the turn's work overlaps a live fork that staffs no ask.",
			overlap_task: "the turn's work overlaps an open memory task.",
			untracked_task: "the turn works on an open memory task of a tracked project that names no issue or ticket.",
		},
		labels: { new_ask: "work add", overlap_ask: "work link ask", overlap_issue: "work link issue", overlap_fork: "work link fork", overlap_task: "work add task", untracked_task: "file an issue or ticket and link it" },
	},
	{
		name: "agreeability",
		label: "Agreeability watcher",
		scope: "lead",
		table: "agreeability",
		forks: ["agreeabilityWatcher", "agreeabilityWatcherModel", "agreeabilityWatcherBudgetUsd"],
		context: ["recent-replies"],
		afkQuiet: true,
		run: 3,
		flags: {
			agreeable_run: "in the recent replies the user accepted each of the lead's last proposals as given, with no pushback, question or change, at least 3 times in a row. Not a single approval, and not a reply to a question the lead asked about the user's own preference. On this flag the lead checks it is not steering the user, then offers real alternatives or asks a challenging question.",
		},
		labels: { agreeable_run: "agreeable run" },
	},
	{
		name: "yappiness",
		label: "Yappiness watcher",
		scope: "lead",
		table: "yappiness",
		forks: ["yappinessWatcher", "yappinessWatcherModel", "yappinessWatcherBudgetUsd"],
		flags: {
			yappy_reply: "the lead's final reply of the turn holds a part the user did not ask for and need not decide, answer or do. Such parts are a recap of the lead's own steps, narration of its process, a status the user can read elsewhere, or detail beyond the question. Quote the extra part. Not a reply that holds only what the user asked for or must act on. On this flag the lead cuts such parts from its next reply.",
		},
		labels: { yappy_reply: "yappy reply" },
	},
];

/**
 * A watcher entry from its flags, each flag key a reply key whose note label is the key with spaces, unless `labels` names one, and whose reply is a list where `lists` names it.
 * @param {{ name: string, label: string, scope: "lead" | "maintenance", flags: Record<string, string>, lists?: string[], labels?: Record<string, string>, sessionEntry?: string, wakes?: boolean, context?: string[], isolate?: boolean, tools?: string[], trigger?: "turn" | "user_message", skip?: string, after?: string, task?: string, act?: string, actOn?: string[], userQuotes?: boolean, followUpOnly?: string[], dryKey?: string, flagsKey?: string, afkQuiet?: boolean, run?: number }} spec
 * @param {{ on: boolean, model: string, budget: number, dry: boolean, settings: { model: string, budget: string } }} config
 * @returns {Watcher}
 */
const watcherOf = ({ flags, lists = [], labels = {}, dryKey, ...spec }, config) => ({
	wakes: true,
	context: [],
	isolate: false,
	tools: [],
	actions: [],
	trigger: "turn",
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
	return { ...spec, flags: Object.fromEntries(Object.entries(spec.flags).filter(([key]) => key in named)), labels: named, context: spec.context.filter((/** @type {string} */ each) => each !== "work-asks" && each !== "tracked-projects") };
};

/** The spec, in a host with no work asks, with the overlap_fork flag text that names none. @param {any} spec @param {boolean} asks */
const withoutAsks = (spec, asks) => (asks || !spec.flags.overlap_fork ? spec : { ...spec, flags: { ...spec.flags, overlap_fork: "the turn's work overlaps a live fork." } });

/**
 * The built-in watchers, then each valid `watchers` entry of pi-context/forks.json whose name is new, from `read`, which returns a forks.json value by key.
 * The host's `afk` says whether the session is AFK, and an `afkQuiet` watcher's `on` reads it each time, so it is off while the session is AFK. Its `asks` is false where the host has no work asks. They default to pi's: not AFK, with asks.
 * @param {(key: string) => unknown} read
 * @param {{ afk?: () => boolean, asks?: boolean }} [host]
 * @returns {Watcher[]}
 */
export function watcherRegistry(read, { afk = () => false, asks = true } = {}) {
	const builtIn = BUILT_IN.map((full) => {
		const spec = withoutAsks(onlyFlags(full, read), asks);
		const [on, model, budget] = spec.forks.map(read);
		const [modelKey, budgetKey] = spec.settingKeys ?? ["watcher_model", "watcher_budget_usd"];
		const grouped = ["maintenance", "frustration", "work", "agreeability", "yappiness"].includes(spec.table);
		const settings = grouped ? { model: `watcher.${spec.table}_model`, budget: `watcher.${spec.table}_budget_usd` } : { model: `${spec.table}.${modelKey}`, budget: `${spec.table}.${budgetKey}` };
		const watcher = watcherOf(/** @type {any} */ (spec), { on: on === true, model: String(model ?? ""), budget: Number(budget ?? 0), dry: spec.dryKey ? read(spec.dryKey) === true : false, settings });
		return Object.defineProperty(watcher, "on", { get: () => on === true && !(spec.afkQuiet && afk()), enumerable: true });
	});
	const names = new Set(builtIn.map(({ name }) => name));
	const custom = [read("watchers") ?? []].flat().flatMap((/** @type {any} */ entry) => {
		const valid = typeof entry?.name === "string" && entry.flags && typeof entry.flags === "object" && Object.keys(entry.flags).length && !names.has(entry.name);
		if (!valid) return [];
		names.add(entry.name);
		const settings = { model: `watcher.custom.${entry.name}.model`, budget: `watcher.custom.${entry.name}.budget_usd` };
		const spec = { name: entry.name, label: String(entry.label ?? `${entry.name} watcher`), scope: entry.scope === "maintenance" ? "maintenance" : "lead", flags: entry.flags, sessionEntry: entry.sessionEntry || undefined, context: [entry.context ?? []].flat().filter((/** @type {unknown} */ each) => typeof each === "string"), isolate: entry.isolate === true, trigger: entry.trigger === "user_message" ? "user_message" : "turn", actions: [entry.before ?? []].flat().filter((/** @type {unknown} */ each) => typeof each === "string"), ...toolKeys(entry) };
		return [watcherOf(/** @type {any} */ (spec), { on: entry.enabled !== false, model: String(entry.model ?? ""), budget: Number(entry.budgetUsd ?? 0), dry: entry.dryRun === true, settings })];
	});
	return [...builtIn, ...custom];
}

/** The key of the call a watcher joins: its model, shared with the other watchers on it, or its name too when it is isolated. @param {Watcher} watcher */
export const groupKey = ({ model, name, isolate }) => (isolate ? `${model}\0${name}` : model);
/** Whether the watcher skips the turn, as its delta matches the watcher's `skip` pattern. @param {Watcher} watcher @param {string} turn */
export const skipsTurn = ({ skip }, turn) => !!skip && new RegExp(skip, "m").test(turn);
