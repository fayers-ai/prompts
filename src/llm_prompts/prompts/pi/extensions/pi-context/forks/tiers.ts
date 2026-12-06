/** The default model families a tier name can stand for when the install maps no model to it. */
export const DEFAULT_TIERS = ["haiku", "sonnet", "opus"];

/** The `provider/id` of the newest available model of the `tier` family, the first listed on a tie, or undefined without a match. The version is the one or two numbers after the family name in the id. */
export function newestOfTier(tier: string, available: readonly { provider: string; id: string }[]): string | undefined {
	const version = new RegExp(`${tier}[-.]?(\\d{1,2})(?:[-.](\\d{1,2})(?!\\d))?`, "i");
	let best: { rank: number[]; name: string } | undefined;
	for (const { provider, id } of available) {
		const match = version.exec(id);
		if (!match) continue;
		const rank = [Number(match[1]), Number(match[2] ?? 0)];
		if (!best || rank[0] > best.rank[0] || (rank[0] === best.rank[0] && rank[1] > best.rank[1])) best = { rank, name: `${provider}/${id}` };
	}
	return best?.name;
}
