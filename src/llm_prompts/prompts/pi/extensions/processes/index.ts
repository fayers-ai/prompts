// Restarts the background processes a pi reload stops, and sends each pi-processes event to the model once. Before a reload it records the live processes (name, command, directory and watches) from the `processes:request:list` bus channel, as pi-processes stops them all on shutdown. After the reload it sends a `processes-reload` message that asks the model to start each one again with the `process` tool. It drops a legacy `ad-process:notification` copy whose `pi-processes:notification` copy holds the same event, and shows a routine event (a log match or a clean exit) as one dim line in the chat, leaving a failure or kill in pi's full view.
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { Text } from "@earendil-works/pi-tui";
import { latestOf } from "../pi-context/branch.ts";
import { sendOrHold } from "../pi-context/pause/index.ts";

const TYPE = "pi-processes:notification";
const LEGACY_TYPE = "ad-process:notification";

const ROUTINE_KINDS = new Set(["log_match", "log_match_suppressed", "success"]);

type Details = { kind: string; processName: string; summary?: string };
type Message = { role: string; customType?: string; content?: unknown };
const contentOf = (message: Message) => JSON.stringify(message.content);

const RELOAD_TYPE = "processes-reload";
const LIVE_STATUS = new Set(["running", "terminating", "terminate_timeout"]);
const LIST_CHANNEL = "processes:request:list";
const REFRESH_CHANNELS = ["processes:started", "processes:ended", "processes:changed"];

type Wake = { exitAttention?: { success?: string; failure?: string; killed?: string }; watches?: { pattern: string; mode?: string; stream?: string; repeat?: boolean; on?: string; fired?: boolean }[] };
type Listed = { name: string; command: string; cwd?: string; status: string; wake?: Wake };
type Stopped = { name: string; command: string; cwd?: string; notify?: Record<string, unknown> };

/** The `process` tool's `notify` argument that gives a process the same wake conditions again. */
function notifyOf(wake?: Wake): Record<string, unknown> | undefined {
	if (!wake) return undefined;
	const { success, failure, killed } = wake.exitAttention ?? {};
	const logMatches = (wake.watches ?? []).filter((watch) => watch.repeat || !watch.fired).map(({ pattern, mode, stream, on, repeat }) => ({ pattern, mode, stream, on, repeat }));
	const notify = { onSuccess: success, onFailure: failure, onKilled: killed, logMatches: logMatches.length ? logMatches : undefined };
	return JSON.parse(JSON.stringify(notify));
}

const startArgs = ({ name, command, cwd, notify }: Stopped) => JSON.stringify({ action: "start", name, command, cwd, notify });

export default function (pi: ExtensionAPI) {
	/** The live processes, or undefined where nothing answers the list request. */
	const liveProcesses = (): Stopped[] | undefined => {
		const listed: Listed[] = [];
		let answered = false;
		try {
			pi.events.emit(LIST_CHANNEL, { reply: (entries: Listed[]) => { answered = true; listed.push(...entries); } });
		} catch {}
		return answered ? listed.filter(({ status }) => LIVE_STATUS.has(status)).map(({ name, command, cwd, wake }) => ({ name, command, cwd, notify: notifyOf(wake) })) : undefined;
	};
	// pi-processes drops its bus handlers on shutdown, so a list request then may get no answer. This copy is from the last change.
	let snapshot: Stopped[] = [];
	const refresh = () => {
		snapshot = liveProcesses() ?? snapshot;
	};
	const unsubscribe = REFRESH_CHANNELS.map((channel) => pi.events.on(channel, refresh));
	pi.on("tool_result", (event) => {
		if (event.toolName === "process") refresh();
	});
	pi.on("session_shutdown", (event) => {
		if (event.reason === "reload") pi.appendEntry(RELOAD_TYPE, { processes: liveProcesses() ?? snapshot });
		for (const off of unsubscribe) off();
	});
	pi.on("session_start", (event, ctx) => {
		if (event.reason !== "reload") return;
		const entry = latestOf(ctx.sessionManager, (found) => found.type === "custom" && found.customType === RELOAD_TYPE) as { data?: { processes?: Stopped[] } } | undefined;
		const stopped = entry?.data?.processes ?? [];
		if (!stopped.length) return;
		const lines = stopped.map((process) => `- ${process.name}: ${startArgs(process)}`);
		sendOrHold(pi, { customType: RELOAD_TYPE, content: `[processes] The reload stopped ${stopped.length} background process(es). Start each one again now with the \`process\` tool, using these arguments:\n${lines.join("\n")}`, display: true }, { triggerTurn: true });
	});
	// Registered before pi-processes loads, so pi uses this renderer for the type. Returning undefined draws pi's default box with the full content.
	pi.registerMessageRenderer<Details>(TYPE, ({ details }, { outputPad }, theme) =>
		details && ROUTINE_KINDS.has(details.kind) ? new Text(theme.fg("dim", details.summary ?? `Process "${details.processName}" ${details.kind}`), outputPad, 0) : undefined,
	);
	pi.on("context", (event) => {
		const messages = event.messages as Message[];
		const sent = new Set(messages.filter((message) => message.role === "custom" && message.customType === TYPE).map(contentOf));
		const kept = messages.filter((message) => !(message.role === "custom" && message.customType === LEGACY_TYPE && sent.has(contentOf(message))));
		return kept.length === messages.length ? undefined : { messages: kept as typeof event.messages };
	});
}
