import fs from "node:fs";
import path from "node:path";
import { getAgentDir, type SessionEntry } from "@earendil-works/pi-coding-agent";
import { DEFAULT_TIERS, newestOfTier } from "./tiers.ts";
import { COLD_SUMMARY_HEAD, PAST_SUMMARY_END } from "./summary.ts";

const holdsCall = (entry: SessionEntry, toolCallId: string) =>
	entry.type === "message" && entry.message.role === "assistant" && entry.message.content.some((block) => block.type === "toolCall" && block.id === toolCallId);

const SAVED_STATE = new Set(["hide-tools", "pending-asks"]);

/** The entries before the assistant message holding the call, from the last compaction's first kept entry: what the lead's model saw in the last request. The saved state pi and the extensions read from before it stays, chained ahead of them: the system messages that record the tool loadout, tool visibility, pending asks, and each capped result a kept entry names. */
export function seedEntries(branch: readonly SessionEntry[], toolCallId: string): readonly SessionEntry[] {
	const at = branch.findIndex((entry) => holdsCall(entry, toolCallId.split("/")[0]));
	const sent = at < 0 ? branch : branch.slice(0, at);
	const compaction = [...sent].reverse().find((entry) => entry.type === "compaction");
	if (!compaction) return sent;
	const firstKept = Math.max(0, sent.findIndex((entry) => entry.id === compaction.firstKeptEntryId));
	const kept = sent.slice(firstKept);
	const keptText = JSON.stringify(kept);
	const isSaved = (entry: SessionEntry) =>
		(entry.type === "message" && entry.message.role === "system") ||
		(entry.type === "custom" && (SAVED_STATE.has(entry.customType) || (entry.customType === "result-cap" && keptText.includes((entry.data as { ref: string }).ref))));
	const chained = [...sent.slice(0, firstKept).filter(isSaved), ...kept];
	return chained.map((entry, index) => ({ ...entry, parentId: chained[index - 1]?.id ?? null }));
}

type CappedEntry = SessionEntry & { type: "custom"; customType: string; data?: { ref: string; text: string } };
const cappedText = (entries: readonly SessionEntry[], ref: string) => (entries as readonly CappedEntry[]).filter((entry) => entry.type === "custom" && entry.customType === "result-cap" && entry.data?.ref === ref).at(-1)?.data?.text;

export const NAMED_REF_MAX_CHARS = 20_000;

const REF_BLOCK = "\n\nText of ref ";

/** The task a fork message holds: the text after its first `Task: ` after any session summary, without the ref blocks `withNamedRefs` appended. */
export function taskOfMessage(message: string): string | undefined {
	const pastEnd = message.lastIndexOf(PAST_SUMMARY_END);
	const cold = message.indexOf(COLD_SUMMARY_HEAD);
	const from = pastEnd >= 0 ? pastEnd + PAST_SUMMARY_END.length : cold >= 0 ? message.lastIndexOf("\n\nTask: ") + 2 : 0;
	const at = message.indexOf("Task: ", from);
	if (at < 0) return undefined;
	const task = message.slice(at + "Task: ".length);
	const refs = task.indexOf(REF_BLOCK);
	return refs < 0 ? task : task.slice(0, refs);
}

/** `text` with the text of each of the lead's result refs it names appended, up to `NAMED_REF_MAX_CHARS` each, so the fork can read them. Refs the fork's copied session `seen` already holds stay out. */
export function withNamedRefs(branch: readonly SessionEntry[], text: string, seen: readonly SessionEntry[] = []): string {
	const named = [...new Set(text.match(/\b(?:rc|fold)-[\w-]+(?:\/\d+)?/g) ?? [])];
	const appended = named.flatMap((ref) => {
		const full = cappedText(seen, ref) === undefined ? cappedText(branch, ref) : undefined;
		if (full === undefined) return [];
		const cut = full.length > NAMED_REF_MAX_CHARS ? `\n[cut at ${NAMED_REF_MAX_CHARS} of ${full.length} chars]` : "";
		return [`Text of ref ${ref}:\n${full.slice(0, NAMED_REF_MAX_CHARS)}${cut}`];
	});
	return [text, ...appended].join("\n\n");
}

/** The model a fork's `model` names: a provider/id as given, or a tier alias from the installed `pi-context/models.json`. A default tier the install maps nothing for resolves to the newest `available` model of its family, else stays as named. */
export function resolveModel(model: string, agentDir = getAgentDir(), available: Parameters<typeof newestOfTier>[1] = []): string {
	if (model.includes("/")) return model;
	let tiers: Record<string, string> = {};
	try {
		tiers = JSON.parse(fs.readFileSync(path.join(agentDir, "pi-context", "models.json"), "utf8"));
	} catch {}
	const [tier, effort] = model.split(":", 2);
	const resolved = tiers[tier] ?? (DEFAULT_TIERS.includes(tier) ? (newestOfTier(tier, available) ?? tier) : undefined);
	if (!resolved) throw new Error(`unknown model tier ${tier}: use provider/id or one of ${Object.keys(tiers).sort().join(", ")}`);
	return effort ? `${resolved}:${effort}` : resolved;
}

/** A warm fork copies the session, so one over this many tokens of context starts cold with a summary instead. A resumed fork whose prompt cache expired does so past 0.4 times that, since a warm resume would write its whole context to the cache again. */
