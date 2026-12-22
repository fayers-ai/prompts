// The turn-waste context source: tool calls of a turn that repeat, differ only in numbers, page a result by offset or read a path again. Keep it free of pi imports.
const CALL = /^(?:assistant: )?call (\S+) (.*)$/;
const NUMBER = /(?<![\w.])\d+(?:\.\d+)?(?![\w])/g;
const PI_READ_TOOLS = { names: ["read"], pathKey: "path" };

/** @param {string} raw */
const parse = (raw) => {
	try {
		return JSON.parse(raw);
	} catch {
		return undefined;
	}
};

/**
 * Groups values by key, in first-seen order.
 * @template T
 * @param {T[]} items
 * @param {(item: T) => string | undefined} keyOf
 * @returns {Map<string, T[]>}
 */
const groupBy = (items, keyOf) => {
	/** @type {Map<string, T[]>} */
	const groups = new Map();
	for (const item of items) {
		const key = keyOf(item);
		if (key !== undefined) groups.set(key, [...(groups.get(key) ?? []), item]);
	}
	return groups;
};

/** @param {string} tool @param {{ raw: string }[]} list */
const identical = (tool, list) => {
	const total = [...groupBy(list, ({ raw }) => raw).values()].filter((same) => same.length > 1).reduce((sum, same) => sum + same.length, 0);
	return total ? [`- ${tool} called ${total} times with identical arguments`] : [];
};

/** @param {string} tool @param {{ raw: string }[]} list */
const numbersOnly = (tool, list) =>
	[...groupBy(list, ({ raw }) => raw.replace(NUMBER, "#")).values()]
		.map((same) => new Set(same.map(({ raw }) => raw)).size)
		.filter((size) => size > 1)
		.map((size) => `- ${tool} called ${size} times with arguments that differ only in numbers`);

/** @param {{ args?: any }[]} list */
const paged = (list) =>
	[...groupBy(list, ({ args }) => (typeof args?.ref === "string" ? args.ref : undefined))]
		.map(([ref, same]) => ({ ref, offsets: same.map(({ args }) => Number(args.offset ?? 0)) }))
		.filter(({ offsets }) => offsets.length > 1 && offsets.every((n, i) => i === 0 || n > offsets[i - 1]))
		.map(({ ref, offsets }) => `- result_fetch ${ref} fetched at consecutive offsets ${offsets.join(", ")}`);

/** @param {{ args?: any }[]} list @param {string} pathKey */
const reread = (list, pathKey) =>
	[...groupBy(list, ({ args }) => (typeof args?.[pathKey] === "string" ? args[pathKey] : undefined))]
		.filter(([, same]) => same.length > 1)
		.map(([file, same]) => `- read ${file} ${same.length} times`);

/**
 * Lists the waste in the tool calls of a transcript delta, one line per hit, or "" for none.
 * The host's `readTools` names its read tools and their path argument key, and defaults to pi's.
 * @param {string} delta
 * @param {{ readTools?: { names: string[], pathKey: string } }} [host]
 * @returns {string}
 */
export function turnWaste(delta, { readTools = PI_READ_TOOLS } = {}) {
	const calls = String(delta)
		.split("\n")
		.flatMap((line) => {
			const match = CALL.exec(line);
			return match ? [{ tool: match[1], raw: match[2], args: parse(match[2]) }] : [];
		});
	const hits = [...groupBy(calls, ({ tool }) => tool)].flatMap(([tool, list]) => [
		...identical(tool, list),
		...numbersOnly(tool, list),
		...(tool === "result_fetch" ? paged(list) : []),
		...(readTools.names.includes(tool) ? reread(list, readTools.pathKey) : []),
	]);
	return [...new Set(hits)].join("\n");
}
