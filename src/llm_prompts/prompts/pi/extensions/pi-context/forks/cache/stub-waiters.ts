// Keeps the cold workers that wait on a stub build across a reload: the session saves them at shutdown, and the next session starts them again.
import { randomUUID } from "node:crypto";
import type { ExtensionAPI, SessionEntry } from "@earendil-works/pi-coding-agent";
import { entriesOf } from "../../branch.ts";
import { CONTINUING_STARTS, isLive, type Registry, type StubWaiter } from "../../registry.ts";

export const STUB_WAITERS = "stub-waiters";

type Waiter = { name: string; params: Record<string, unknown> };

/** Names a new fork `name`, or a random name. Throws when a cold worker of that name waits for its stub, as both would start in one worktree, unless `starting` is that worker. Throws when a live fork of that name runs the same `task`, as that is a duplicate run. */
export function forkName(registry: Registry, name = `fork-${randomUUID().slice(0, 6)}`, starting = false, task?: string): string {
	const stub = starting ? undefined : registry.stubWaiters.get(name)?.waitsFor;
	if (stub) throw new Error(`fork ${name} waits for ${stub} to start. Run fork_cancel on it first, or pick another name`);
	if (!starting && task !== undefined && runsTask(registry, name, task)) throw new Error(`fork ${name} is already running this task. Wait for its result, or run fork_steer on it`);
	return name;
}

const runsTask = (registry: Registry, name: string, task: string) => registry.all().some((run) => isLive(run) && !run.stub && run.name === name && run.task === task);

/** Tracks the cold workers waiting on a stub build in `registry`. `closing` tells whether the session is shutting down. */
export function stubWaiters(pi: ExtensionAPI, closing: () => boolean, registry: Registry) {
	const pending = new Map<string, Waiter["params"]>();
	let restored: Waiter[] = [];
	let saved = false;
	return {
		/** Runs `wait` for the worker `name` started with `params`, and calls `fail` on an error outside a shutdown. */
		async wait(waiter: StubWaiter, params: Waiter["params"], wait: () => Promise<unknown>, fail: (error: unknown) => void) {
			const { name } = waiter;
			pending.set(name, params);
			registry.addWaiter(waiter);
			try {
				await wait();
			} catch (error) {
				if (closing()) return;
				fail(error);
			}
			pending.delete(name);
			registry.removeWaiter(name);
		},
		/** Forgets the worker `name`, so a reload does not start it again. */
		drop(name: string) {
			pending.delete(name);
			registry.removeWaiter(name);
		},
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
		/** The restored workers not yet started again, forgotten as waiters of the session that saved them. */
		take() {
			for (const { name } of restored) registry.removeWaiter(name);
			return restored.splice(0);
		},
	};
}
