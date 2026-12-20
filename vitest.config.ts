// Vitest config for tests/ts. Run through `just test-ts` and `just test-ts-affected`, which set the worker count and timeouts.
import { defineConfig } from "vitest/config";

export default defineConfig({
	test: {
		include: ["tests/ts/**/*.test.ts"],
		pool: "forks",
		setupFiles: ["./tests/ts/clean-env.ts", "./tests/ts/setup/no-systemd.ts"],
		testTimeout: Number(process.env.TS_TEST_CASE_TIMEOUT_MS ?? 60_000),
		hookTimeout: Number(process.env.TS_TEST_CASE_TIMEOUT_MS ?? 60_000),
		globals: false,
		restoreMocks: false,
	},
});
