// Caches the session branch between events, read again only after an entry is added, the leaf moves or the session changes.
import type { ExtensionContext, SessionEntry } from "@earendil-works/pi-coding-agent";

type Full = ExtensionContext["sessionManager"];
type Manager = Partial<Pick<Full, "getLeafId" | "getEntry" | "getSessionId" | "getBranch">> & { getEntryCount?: () => number };
type Cached = { key: string; leaf: string; entries: SessionEntry[] };

// Kept on the manager under a global symbol, so every loaded copy of this module reads the same cache.
const CACHE = Symbol.for("llm-prompts.session-walk-cache");
const cacheOf = (manager: Manager): { branch?: Cached } =>
	((manager as unknown as Record<symbol, object>)[CACHE] ??= {});
const tracked = (manager: Manager) => !!(manager.getLeafId && manager.getEntry && manager.getEntryCount && manager.getSessionId);
const keyOf = (manager: Manager) => `${manager.getSessionId!()}:${manager.getLeafId!()}:${manager.getEntryCount!()}`;

/** The session's current branch, root first, as getBranch() returns it. The cached array is returned as is, so callers MUST NOT change it. Entries are append-only, so a moved leaf extends the cached branch from the old leaf. */
export function branchOf(manager: Manager): readonly SessionEntry[] {
	if (!tracked(manager)) return manager.getBranch!();
	const cache = cacheOf(manager);
	const key = keyOf(manager);
	if (cache.branch?.key !== key) {
		const added: SessionEntry[] = [];
		let current = manager.getEntry!(manager.getLeafId!() ?? "");
		const previous = cache.branch?.key.startsWith(`${manager.getSessionId!()}:`) ? cache.branch : undefined;
		while (current && current.id !== previous?.leaf) {
			added.push(current);
			current = current.parentId ? manager.getEntry!(current.parentId) : undefined;
		}
		const base = current && previous ? previous.entries : [];
		cache.branch = { key, leaf: manager.getLeafId!() ?? "", entries: base.concat(added.reverse()) };
	}
	return cache.branch.entries;
}
