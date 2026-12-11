// Keeps the cold workers that wait on a stub build across a reload: the session saves them at shutdown, and the next session starts them again.
import type { ExtensionAPI, SessionEntry } from "@earendil-works/pi-coding-agent";
import { entriesOf } from "../../branch.ts";
import { CONTINUING_STARTS } from "../../registry.ts";

export const STUB_WAITERS = "stub-waiters";

type Waiter = { name: string; params: Record<string, unknown> };

/** Tracks the cold workers waiting on a stub build. `closing` tells whether the session is shutting down. */
export function stubWaiters(pi: ExtensionAPI, closing: () => boolean) {
	const pending = new Map<string, Waiter["params"]>();
	let restored: Waiter[] = [];
	let saved = false;
	return {
		/** Runs `wait` for the worker `name` started with `params`, and calls `fail` on an error outside a shutdown. */
		async wait(name: string, params: Waiter["params"], wait: () => Promise<unknown>, fail: (error: unknown) => void) {
			pending.set(name, params);
			try {
				await wait();
			} catch (error) {
				if (closing()) return;
				fail(error);
			}
			pending.delete(name);
		},
		/** Forgets the worker `name`, so a reload does not start it again. */
		drop: (name: string) => void pending.delete(name),
		/** Saves the waiting workers, or clears a saved list this session restored. */
		save() {
			if (pending.size || saved) pi.appendEntry(STUB_WAITERS, [...pending].map(([name, params]) => ({ name, params })));
		},
		/** Reads the workers the last session saved, on a start that continues it. */
		restore(reason: string, manager: Parameters<typeof entriesOf>[0]) {
			const latest = entriesOf(manager).filter((entry): entry is SessionEntry & { type: "custom" } => entry.type === "custom" && entry.customType === STUB_WAITERS).at(-1);
			restored = CONTINUING_STARTS.includes(reason) ? ((latest?.data as Waiter[] | undefined) ?? []) : [];
			saved = restored.length > 0;
		},
		/** The restored workers not yet started again. */
		take: () => restored.splice(0),
	};
}
