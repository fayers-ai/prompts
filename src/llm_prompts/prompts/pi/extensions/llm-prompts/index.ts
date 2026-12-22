// Loads the llm-prompts pi features as one extension, each in the order FEATURES lists. Each feature file's header names its commands, config and env vars.
// Tools: change_dir, consult, reload_now, restart, sleep, transcript
// Commands: /cd, /earlier, /reload-now, /restart, /status
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import bashCwd from "./shell/bash-cwd.ts";
import cacheMissNotice from "./cache-miss-notice.ts";
import cacheWarming from "./cache-warming.ts";
import cd from "./cd.ts";
import earlierChat from "./chat/earlier.ts";
import codemodeSleep from "./codemode-sleep.ts";
import codemodeWaitUntil from "./codemode-wait-until.ts";
import consult from "./consult.ts";
import contextDedupe from "./context-dedupe.ts";
import contextUsageCache from "./context-usage-cache.ts";
import dimSources from "./dim-sources.ts";
import herdrCoreForksWorking from "./herdr-core-forks-working.ts";
import herdrForksWorking from "./herdr-forks-working.ts";
import herdrMouse from "./herdr-mouse.ts";
import herdrPermissionBlocked from "./herdr-permission-blocked.ts";
import herdrPromptQueue from "./herdr-prompt-queue.ts";
import hideTools from "./hide-tools.ts";
import longLinks from "./long-links.ts";
import mcpReconnect from "./mcp-reconnect.ts";
import noYap from "./no-yap.ts";
import reloadNow from "./reload-now.ts";
import replyLint from "./reply-lint.ts";
import restart from "./restart.ts";
import statusShortcuts from "./status-shortcuts.ts";
import testOutputFold from "./test-output-fold.ts";
import transcript from "./transcript.ts";
import usageLedger from "./usage-ledger.ts";

/** The features in load order: a feature's handlers run before those of the features after it. */
const FEATURES: ((pi: ExtensionAPI) => void)[] = [bashCwd, cacheMissNotice, cacheWarming, cd, earlierChat, codemodeSleep, codemodeWaitUntil, consult, contextDedupe, contextUsageCache, dimSources, herdrCoreForksWorking, herdrForksWorking, herdrMouse, herdrPermissionBlocked, herdrPromptQueue, hideTools, longLinks, mcpReconnect, noYap, reloadNow, replyLint, restart, statusShortcuts, testOutputFold, transcript, usageLedger];

export default function (pi: ExtensionAPI) {
	for (const feature of FEATURES) feature(pi);
}
