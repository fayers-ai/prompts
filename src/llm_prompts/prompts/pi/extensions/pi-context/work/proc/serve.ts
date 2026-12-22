import { runner } from "./runner.ts";

/** A watch of one source in the shared `fai-prompts watch serve` process. `onEvent` gets the label and fields of each event, `onError` the text of an error event or "" where the process ended. */
export type ServeWatch = { source: string; args: string[]; onEvent(label: string, fields: Record<string, string>): void; onError(text: string, stderr: string): void };

const RETRY_MS = 30_000;
const RETRY_MAX_MS = 600_000;
const retryMs = () => Number(process.env.PI_CONTEXT_STREAM_RETRY_MS) || RETRY_MS;
/** The text an error event ends with where serve dropped the watch. */
const STOPPED = /Watch stopped\.$/;

type Child = ReturnType<typeof runner.spawn>;
let child: Child | undefined;
let errors = "";
let next = 0;
let retry = 0;
/** The wait before each watch serve dropped is added again. It doubles up to RETRY_MAX_MS and resets on an event. */
const delays = new Map<string, number>();
const watches = new Map<string, ServeWatch>();

const send = (op: object) => { try { child?.stdin?.write(`${JSON.stringify(op)}\n`); } catch {} };
const add = (id: string, watch: ServeWatch) => send({ op: "add", id, source: watch.source, args: watch.args });

function onLine(line: string): void {
	try {
		const event = JSON.parse(line) as { id: string; source?: string; fields?: Record<string, string>; error?: string };
		const watch = watches.get(event.id);
		if (!watch) return;
		if (event.error !== undefined) {
			watch.onError(event.error, errors);
			if (STOPPED.test(event.error)) {
				const delay = Math.min(Math.max((delays.get(event.id) ?? 0) * 2, retryMs()), RETRY_MAX_MS);
				delays.set(event.id, delay);
				setTimeout(() => watches.get(event.id) === watch && add(event.id, watch), delay).unref();
			}
		} else if (event.source && event.fields) { retry = 0; delays.delete(event.id); watch.onEvent(event.source, event.fields); }
	} catch {}
}

function start(): void {
	if (child || !watches.size) return;
	const proc = runner.spawn("fai-prompts", ["watch", "serve", "--interval", "60"], { stdio: ["pipe", "pipe", "pipe"] });
	child = proc;
	errors = "";
	proc.stderr?.setEncoding("utf8").on("data", (chunk: string) => (errors = (errors + chunk).slice(-1000)));
	proc.stdin?.on("error", () => {});
	proc.unref();
	for (const stream of [proc.stdin, proc.stdout, proc.stderr]) (stream as unknown as { unref?(): void } | null)?.unref?.();
	let buffer = "";
	proc.stdout?.setEncoding("utf8").on("data", (chunk: string) => {
		const lines = (buffer + chunk).split("\n");
		buffer = lines.pop() ?? "";
		lines.forEach(onLine);
	});
	for (const [id, watch] of watches) add(id, watch);
	let ended = false;
	const end = (failed: boolean) => {
		if (ended) return;
		ended = true;
		if (child === proc) child = undefined;
		if (!failed || !watches.size) return;
		for (const watch of watches.values()) watch.onError("", errors);
		retry = Math.min(Math.max(retry * 2, retryMs()), RETRY_MAX_MS);
		setTimeout(start, retry).unref();
	};
	proc.on("error", () => end(true));
	proc.on("close", (code) => end(code !== 0));
}

/** Watches through the one shared `fai-prompts watch serve` process, started on the first watch and ended with the last, until `signal` aborts. A process that dies is started again after a backoff, with every watch added again. */
export function serveWatch(watch: ServeWatch, signal: AbortSignal): void {
	if (signal.aborted) return;
	const id = String(++next);
	watches.set(id, watch);
	signal.addEventListener("abort", () => {
		watches.delete(id);
		delays.delete(id);
		send({ op: "remove", id });
		if (!watches.size) { retry = 0; child?.stdin?.end(); child = undefined; }
	}, { once: true });
	if (child) add(id, watch); else start();
}

/** Drops every watch and the shared process, for a test to start clean. */
export function stopServe(): void {
	watches.clear();
	delays.clear();
	retry = 0;
	child?.stdin?.end();
	child = undefined;
}
