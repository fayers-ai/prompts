// Setup file: replaces the default fork capper with one that never calls systemd, so no test sets a property on the user's real pi-forks.slice or leaves a pi-fork scope running.
import { vi } from "vitest";

vi.mock("../../../src/llm_prompts/prompts/pi/extensions/pi-context/cap.ts", async (importOriginal) => {
	const actual = await importOriginal<typeof import("../../../src/llm_prompts/prompts/pi/extensions/pi-context/cap.ts")>();
	return { ...actual, capCommand: actual.forkCapper(() => false, () => undefined) };
});
