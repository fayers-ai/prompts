import { execFile, spawn } from "node:child_process";
import { promisify } from "node:util";

/** The child processes the link reads run, which a test replaces. */
export const runner = { execFile: promisify(execFile), spawn };
