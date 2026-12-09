// The root of pi-context's runtime state: fork run dirs, stubs, slots, worktrees and AFK files.
// Env: PI_CONTEXT_STATE_DIR (replaces `pi-context` in the pi agent directory as that root, so processes that share one agent directory keep their own state)
import path from "node:path";
import { getAgentDir } from "@earendil-works/pi-coding-agent";

/** `$PI_CONTEXT_STATE_DIR`, else `pi-context` in `agentDir`, joined with `parts`. */
export const stateDir = (agentDir = getAgentDir(), ...parts: string[]): string => path.join(process.env.PI_CONTEXT_STATE_DIR || path.join(agentDir, "pi-context"), ...parts);
