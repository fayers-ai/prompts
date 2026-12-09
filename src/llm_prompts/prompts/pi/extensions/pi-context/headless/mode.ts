// Decides whether a session runs headless: print or JSON mode, which has no UI, or a top-level session whose client sets PI_CONTEXT_HEADLESS=1, such as an rpc harness that no user watches.
// Env: PI_CONTEXT_HEADLESS (1 marks the session headless even when it has a UI), PI_CONTEXT_CHILD (set in a delegate, which inherits PI_CONTEXT_HEADLESS but stays as its mode makes it)
import type { ExtensionContext } from "@earendil-works/pi-coding-agent";

/** True when no user watches the session, so it must not wait on a user and its last message is its whole output. */
export const isHeadless = (ctx: Pick<ExtensionContext, "hasUI">): boolean => !ctx.hasUI || (process.env.PI_CONTEXT_HEADLESS === "1" && !process.env.PI_CONTEXT_CHILD);
