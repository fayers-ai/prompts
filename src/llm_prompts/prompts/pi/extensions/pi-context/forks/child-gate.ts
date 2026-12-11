// Makes a delegated session take its own fork slot when its parent did not, so a parent that still runs old code and starts forks ungated is held to the current slot and machine load limits.
// Env: PI_CONTEXT_GATED (set to 1 by a parent that took a slot for the child before it started), PI_CONTEXT_SLOTS_DIR (the shared slot directory the parent passes)
import path from "node:path";
import { getAgentDir, type ExtensionAPI } from "@earendil-works/pi-coding-agent";
import type { Role } from "../roles.ts";
import { maxLive, maxReaders } from "./settings.ts";
import { Slots, sharedSlotsDir } from "./slots.ts";

/** Holds the child's session start and first agent run until a slot is free, then keeps the slot until the process exits, where its pid no longer holds it. Does nothing when the parent took a slot. */
export function gateUngatedChild(pi: Pick<ExtensionAPI, "on">, role: Pick<Role, "writes">, agentDir = getAgentDir()): void {
	if (process.env.PI_CONTEXT_GATED) return;
	const slots = role.writes ? new Slots(() => maxLive(agentDir)) : new Slots(() => maxReaders(agentDir), path.join(sharedSlotsDir(), "readers"));
	let held: Promise<void> | undefined;
	const hold = () =>
		(held ??= new Promise<void>((resolve, reject) => {
			slots.run(() => new Promise<void>(() => resolve())).catch(reject);
		}));
	pi.on("session_start", hold);
	pi.on("before_agent_start", hold);
}
