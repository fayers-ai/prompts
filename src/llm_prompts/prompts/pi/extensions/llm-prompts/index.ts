// Loads the llm-prompts pi features as one extension, each in the order FEATURES lists. Each feature file's header names its commands, config and env vars.
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import dimSources from "./dim-sources.ts";
import herdrMouse from "./herdr-mouse.ts";
import hideTools from "./hide-tools.ts";
import longLinks from "./long-links.ts";
import noYap from "./no-yap.ts";
import replyLint from "./reply-lint.ts";

/** The features in load order: a feature's handlers run before those of the features after it. */
const FEATURES: ((pi: ExtensionAPI) => void)[] = [dimSources, herdrMouse, hideTools, longLinks, noYap, replyLint];

export default function (pi: ExtensionAPI) {
	for (const feature of FEATURES) feature(pi);
}
