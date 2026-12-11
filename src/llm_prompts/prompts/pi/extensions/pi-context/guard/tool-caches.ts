// Lists the package manager caches a writer's shell commands may write to, from env and XDG defaults. Read by roles.ts.
import os from "node:os";
import path from "node:path";

/** The pnpm store and uv cache directories, so `pnpm install` and `uv sync` can fill them from a worktree. */
export function toolCacheRoots(env: NodeJS.ProcessEnv = process.env, home = os.homedir()): string[] {
	const data = env.XDG_DATA_HOME || path.join(home, ".local", "share");
	const cache = env.XDG_CACHE_HOME || path.join(home, ".cache");
	return [env.npm_config_store_dir, env.PNPM_HOME, path.join(data, "pnpm"), env.UV_CACHE_DIR, path.join(cache, "uv")].filter((root): root is string => !!root && path.isAbsolute(root));
}
