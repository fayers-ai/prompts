// Loads the llm-prompts pi features as one extension, each in the order FEATURES lists. Each feature file's header names its commands, config and env vars.
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import cd from "./cd.ts";
import codemodeSleep from "./codemode-sleep.ts";
import codemodeWaitUntil from "./codemode-wait-until.ts";
import dimSources from "./dim-sources.ts";
import herdrMouse from "./herdr-mouse.ts";
import hideTools from "./hide-tools.ts";
import longLinks from "./long-links.ts";
import noYap from "./no-yap.ts";
import reloadNow from "./reload-now.ts";
import replyLint from "./reply-lint.ts";
import restart from "./restart.ts";

/** The features in load order: a feature's handlers run before those of the features after it. */
const FEATURES: ((pi: ExtensionAPI) => void)[] = [cd, codemodeSleep, codemodeWaitUntil, dimSources, herdrMouse, hideTools, longLinks, noYap, reloadNow, replyLint, restart];

export default function (pi: ExtensionAPI) {
	for (const feature of FEATURES) feature(pi);
}
