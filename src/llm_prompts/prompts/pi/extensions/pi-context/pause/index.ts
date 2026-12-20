// Pauses the whole session in one step: stops every live fork (fork_resume continues each one) and every background process, and holds each note that would start a turn or nudge main until a resume delivers it.
// Commands: /pause (stop all forks and processes and hold notes), /unpause (deliver the held notes)
import type { ExtensionAPI, ExtensionCommandContext } from "@earendil-works/pi-coding-agent";
import { Type } from "typebox";
import type { Background } from "../background.ts";
import { detach } from "../../core/detached.js";

type Message = Parameters<ExtensionAPI["sendMessage"]>[0];
type Options = Parameters<ExtensionAPI["sendMessage"]>[1];
type Sender = Pick<ExtensionAPI, "sendMessage">;
type Pause = { paused: boolean; compacting: boolean; held: { message: Message; options?: Options }[] };

const KEY = Symbol.for("llm-prompts.pi-context.pause");
const state = (): Pause => ((globalThis as Record<symbol, Pause>)[KEY] ??= { paused: false, compacting: false, held: [] });
const LIVE_STATUS = new Set(["running", "terminating", "terminate_timeout"]);

/** Whether a pause holds notes and refuses new forks. */
export const isPaused = () => state().paused;

/** Sends a message to the session, dropping it where a reload made `pi` stale, or holds it while paused or compacting so it starts no turn until a resume or the compaction's end. */
export function sendOrHold(pi: Sender, message: Message, options?: Options) {
	if (state().paused || state().compacting) state().held.push({ message, options });
	else detach(() => pi.sendMessage(message, options))();
}

/** Throws while paused, so no fork starts. */
export function assertNotPaused() {
	if (state().paused) throw new Error("the session is paused: no fork starts until /unpause");
}

type Listed = { id: string; name: string; status: string };
type Bus = ExtensionAPI["events"];

/** Kills each live pi-processes process, and returns their names. */
async function stopProcesses(events: Bus): Promise<string[]> {
	const listed: Listed[] = [];
	try {
		events.emit("processes:request:list", { reply: (entries: Listed[]) => listed.push(...entries) });
	} catch {}
	const live = listed.filter(({ status }) => LIVE_STATUS.has(status));
	await Promise.all(live.map(({ id }) => new Promise<void>((resolve) => {
		const timer = setTimeout(resolve, 5000);
		timer.unref?.();
		events.emit("processes:command:kill", { id, timeoutMs: 3000, reply: () => {
			clearTimeout(timer);
			resolve();
		} });
	})));
	return live.map(({ name }) => name);
}

/** Pauses: stops every live fork and process, and holds notes. Returns what it stopped. */
export async function pause(background: Background, events: Bus): Promise<{ forks: string[]; processes: string[]; already: boolean }> {
	const already = state().paused;
	state().paused = true;
	const forks = background.cancelAll();
	return { forks, processes: await stopProcesses(events), already };
}

/** Delivers the held notes in order once no pause or compaction holds them. */
function flush(pi: Sender): number {
	const held = state().held.splice(0);
	for (const { message, options } of held) detach(() => pi.sendMessage(message, options))();
	return held.length;
}

/** Resumes: delivers each held note in order. Returns how many. */
export function resume(pi: Sender): number {
	state().paused = false;
	return state().compacting ? 0 : flush(pi);
}

const pausedText = ({ forks, processes, already }: Awaited<ReturnType<typeof pause>>) =>
	`${already ? "already paused. " : "paused. "}stopped ${forks.length} fork(s)${forks.length ? ` (${forks.join(", ")}: fork_resume continues each)` : ""} and ${processes.length} process(es)${processes.length ? ` (${processes.join(", ")})` : ""}. Notes are held and no fork starts until resume.`;

/** Registers the pause tool and the /pause and /unpause commands. */
export function registerPause(pi: ExtensionAPI, background: Background) {
	pi.on("session_before_compact", () => {
		state().compacting = true;
	});
	for (const end of ["session_compact", "session_compact_failed"] as const) pi.on(end as "session_compact", () => {
		state().compacting = false;
		if (!state().paused) flush(pi);
	});
	const doPause = async () => pausedText(await pause(background, pi.events));
	const doResume = () => `resumed. delivered ${resume(pi)} held note(s).`;
	pi.registerTool({
		name: "pause",
		label: "Pause",
		description: "Stop all work at once: cancels every live fork (fork_resume continues each), kills every background process, and holds notes and nudges so none starts a turn. With resume true, ends the pause and delivers the held notes.",
		promptSnippet: "Pause all forks, processes and wake-ups at once, or resume",
		parameters: Type.Object({ resume: Type.Optional(Type.Boolean({ description: "End the pause and deliver the held notes" })) }),
		async execute(_id, params) {
			return { content: [{ type: "text" as const, text: params.resume ? doResume() : await doPause() }], details: {} };
		},
	});
	const notify = (ctx: ExtensionCommandContext, text: string) => ctx.ui.notify(text, "info");
	pi.registerCommand("pause", { description: "Stop every fork and background process and hold wake-ups until /unpause", handler: async (_args, ctx) => notify(ctx, await doPause()) });
	pi.registerCommand("unpause", { description: "End a pause and deliver the held notes", handler: async (_args, ctx) => notify(ctx, doResume()) });
}
