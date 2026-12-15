/** The tier names a refused fork's message offers. */
const TIERS = "agent worker@haiku for exact lookups, worker@sonnet for mechanical work, reasoner@opus for reasoning";

/** True when `agent` or `model` names a judgment tier: a reasoner or reviewer agent, or an opus model. */
const judgment = (agent: string | undefined, model: string | undefined) => (agent !== undefined && /^(reasoner|reviewer)\b|@opus/.test(agent)) || (model !== undefined && /opus/i.test(model));

/** The reason a lead's fork call is refused for running at the lead's own model or on a judgment tier without a reason, else undefined. `lead` is false for a fork a non-team child starts. */
export function tierRefusal(params: { role?: string; agent?: string; model?: string; from?: string; reason?: string }, lead: boolean): string | undefined {
	if (!lead || (params.role !== "writer" && params.role !== "team")) return undefined;
	if (params.agent === undefined && params.model === undefined && params.from === undefined) return `a ${params.role} fork needs an agent, model or from, else it runs at your own model. Pick the tier: ${TIERS}`;
	if (params.role === "writer" && params.from === undefined && judgment(params.agent, params.model) && !params.reason?.trim()) return `a writer fork on a judgment tier needs a short reason, such as why this is not mechanical work. Else use ${TIERS.replace(", reasoner@opus for reasoning", "")}`;
	return undefined;
}
