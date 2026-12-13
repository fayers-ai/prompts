// The reader of a tool watcher child's `--mode json` event lines. Keep it free of pi imports.

/**
 * Adds an ended assistant message's usage, turn and text to the reader's running reply.
 * @param {{ usage: any, text: string, texts: string[], turns: number, inFlight: boolean }} reply
 * @param {any} message
 */
function endMessage(reply, message) {
	reply.inFlight = false;
	reply.turns += 1;
	for (const key of /** @type {const} */ (["input", "output", "cacheRead", "cacheWrite", "totalTokens"])) reply.usage[key] += message.usage?.[key] ?? 0;
	for (const key of /** @type {const} */ (["input", "output", "cacheRead", "cacheWrite", "total"])) reply.usage.cost[key] += message.usage?.cost?.[key] ?? 0;
	const said = [message.content ?? []].flat().flatMap((/** @type {any} */ block) => (block?.type === "text" && block.text ? [block.text] : [])).join("");
	if (said) {
		reply.text = said;
		reply.texts.push(said);
	}
}

/**
 * A reader of a child's `--mode json` event lines as they arrive. `push` takes a chunk and `end` the last partial line, and each returns the running totals: the usage summed over the ended assistant messages, the last assistant text, every assistant text, the number of ended assistant messages, and whether an assistant message has started but not ended.
 */
export function childReplyReader() {
	const usage = { input: 0, output: 0, cacheRead: 0, cacheWrite: 0, totalTokens: 0, cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0, total: 0 } };
	const reply = { usage, text: "", texts: /** @type {string[]} */ ([]), turns: 0, inFlight: false };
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
