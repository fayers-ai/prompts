import { readFileSync } from "node:fs";

const defaults = JSON.parse(readFileSync(new URL("../../../../src/llm_prompts/prompts/pi/extensions/pi-context/settings-defaults.json", import.meta.url), "utf8"));

export const MAX_LOAD_PER_CORE: number = defaults.maxLoadPerCore;
export const WARM_FORK_MAX_TOKENS: number = defaults.warmForkMaxTokens;
export const TRIM_STEP_TOKENS: number = defaults.trimStepTokens;
