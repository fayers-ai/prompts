// Queues a Herdr agent prompt or herdr-core `hc send` (a paste in its `<hc from=...>` tag) that arrives while the user has a draft, so it does not join and submit the draft. A queued prompt is sent with the next run, or as a new turn once the session is idle and the user has not typed for QUIET_MS. On shutdown, unsent prompts go back into the editor and into a notice, which a fork or quit can still discard.
// Env: HERDR_ENV (1 when running inside Herdr), HC_TERMINAL_ID (set in a herdr-core terminal)
import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent";
import { detach } from "../core/detached.js";

/** `herdr agent prompt` presses Enter 300ms after its paste, so a faster Enter is the user's. */
export const HERDR_ENTER_DELAY_MS = 300;
const HERDR_WINDOW_MS = [HERDR_ENTER_DELAY_MS - 50, HERDR_ENTER_DELAY_MS + 200];
/** `hc send` presses Enter about 200ms after its paste. */
const HC_WINDOW_MS = [0, 500];
export const QUIET_MS = 2000;
const STATUS_KEY = "herdr-prompt-queue";
const PASTE = /^\x1b\[200~([\s\S]*)\x1b\[201~$/;
const HC_MESSAGE = /^<hc from="[^"]*"[^>]*>[\s\S]*<\/hc>\s*$/;
const ENTER = /^(?:\r|\x1b\[13(?:;1(?::1)?)?u)$/;

export default function (pi: ExtensionAPI) {
	let unsubscribe: (() => void) | undefined;
	let held: { text: string; draft: string; at: number } | undefined;
	let queued: string[] = [];
	let compacting = false;
	let quiet: ReturnType<typeof setTimeout> | undefined;

	const showStatus = (ctx: ExtensionContext) =>
		ctx.ui.setStatus(STATUS_KEY, queued.length > 0 ? `herdr prompt queued (${queued.length}), sent when you pause typing` : undefined);
	const arm = (ctx: ExtensionContext) => {
		clearTimeout(quiet);
		quiet = undefined;
		if (queued.length > 0)
			quiet = setTimeout(
				detach(() => {
					quiet = undefined;
					if (unsubscribe && queued.length > 0 && !compacting && ctx.isIdle()) send(ctx);
				}),
				QUIET_MS,
			);
	};
	const send = (ctx: ExtensionContext) => {
		clearTimeout(quiet);
		quiet = undefined;
		for (const text of queued) pi.sendUserMessage(text, { deliverAs: "followUp" });
		queued = [];
		showStatus(ctx);
	};
	const sendWhenRunning = (ctx: ExtensionContext) => {
		if (queued.length > 0 && !compacting && !ctx.isIdle()) send(ctx);
		else arm(ctx);
	};

	pi.on("session_start", (_event, ctx) => {
		clearTimeout(quiet);
		unsubscribe?.();
		unsubscribe = undefined;
		const herdr = process.env.HERDR_ENV === "1";
		const window = herdr ? HERDR_WINDOW_MS : process.env.HC_TERMINAL_ID ? HC_WINDOW_MS : undefined;
		if (ctx.mode !== "tui" || window === undefined) return;
		unsubscribe = ctx.ui.onTerminalInput((data) => {
			const paste = held;
			held = undefined;
			const gap = paste ? Date.now() - paste.at : -1;
			if (paste && ENTER.test(data) && gap >= window[0] && gap <= window[1]) {
				const now = ctx.ui.getEditorText();
				if (now !== paste.draft) {
					// shortcut: the restore puts the cursor at the end and expands [paste #N] markers inline, upgrade when pi exposes cursor and paste-marker APIs to extensions.
					ctx.ui.setEditorText(paste.draft);
					queued.push(paste.text);
					showStatus(ctx);
					sendWhenRunning(ctx);
					return { consume: true };
				}
			}
			const text = PASTE.exec(data)?.[1];
			const draft = ctx.ui.getEditorText();
			if (text !== undefined && draft !== "" && (herdr || HC_MESSAGE.test(text))) held = { text, draft, at: Date.now() };
			else if (queued.length > 0 && !ENTER.test(data)) arm(ctx);
		});
	});
	pi.on("agent_start", (_event, ctx) => {
		if (queued.length > 0 && !compacting) send(ctx);
	});
	pi.on("agent_settled", (_event, ctx) => arm(ctx));
	pi.on("session_before_compact", () => {
		compacting = true;
	});
	const compacted = (_event: unknown, ctx: ExtensionContext) => {
		compacting = false;
		setImmediate(detach(() => unsubscribe && sendWhenRunning(ctx)));
	};
	pi.on("session_compact", compacted);
	pi.on("session_compact_failed", compacted);
	pi.on("session_shutdown", (_event, ctx) => {
		clearTimeout(quiet);
		unsubscribe?.();
		unsubscribe = undefined;
		held = undefined;
		if (queued.length === 0) return;
		ctx.ui.setEditorText([ctx.ui.getEditorText(), ...queued].filter(Boolean).join("\n"));
		ctx.ui.notify(`herdr-prompt-queue: unsent herdr prompt, put back in the editor:\n${queued.join("\n")}`, "warning");
		queued = [];
		showStatus(ctx);
	});
}
