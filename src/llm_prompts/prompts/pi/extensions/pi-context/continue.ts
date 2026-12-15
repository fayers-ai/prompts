// Sends the note that tells the model to continue after a compaction, reload or directory change, as a custom message the user does not see.
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { sendOrHold } from "./pause/index.ts";

/** customType of the hidden continue note. */
export const CONTINUE_TYPE = "session-continue";

/** Sends `text` to the model without showing it in the TUI, and starts a turn when the agent is idle or runs it after the current turn. */
export const sendContinue = (pi: Pick<ExtensionAPI, "sendMessage">, text: string) =>
	sendOrHold(pi, { customType: CONTINUE_TYPE, content: text, display: false }, { deliverAs: "followUp", triggerTurn: true });
