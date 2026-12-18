// Measures what a warm fork costs against the same calls run inline in main: the median of warm cost over the cost main's own replies show for that many calls at that context size.
// Config: none. Reads main's own sessions in the pi sessions directory and stores `ratio` beside `cutoff` and `calls` in `measured` of pi-context/forks.json.
import fs from "node:fs";
import path from "node:path";
import type { ForkInfo } from "../../usage-sessions.ts";
import { fit, MAX_BYTES, MIN_SAMPLES, WINDOW_MS } from "./measured.ts";

export type Point = { start: number; cost: number };
type Entry = { piContextForkInfo?: ForkInfo; type?: string; message?: { role?: string; provider?: string; model?: string; usage?: { input?: number; cacheRead?: number; cacheWrite?: number; cost?: { total?: number } } } };

/** The priced replies of a main session as (context size, cost) points per `provider/model`. A fork accounting session or unparsable text gives none. */
export function inlinePoints(text: string): Record<string, Point[]> {
	let entries: Entry[];
	try { entries = text.trimEnd().split("\n").map((line) => JSON.parse(line) as Entry); } catch { return {}; }
	if (entries[0]?.piContextForkInfo) return {};
	const out: Record<string, Point[]> = {};
	for (const { type, message } of entries) {
		if (type !== "message" || message?.role !== "assistant" || !message.usage || !message.provider || !message.model) continue;
		const { input = 0, cacheRead = 0, cacheWrite = 0, cost } = message.usage;
		const key = `${message.provider}/${message.model}`;
		out[key] = [...(out[key] ?? []), { start: input + cacheRead + cacheWrite, cost: cost?.total ?? 0 }];
	}
	return out;
}

/** The median over `warms` of warm cost divided by `calls` inline calls at the warm start size, priced by a line through main's points. Undefined without `MIN_SAMPLES` of each or a line that prices a call at zero or less. */
export function inlineRatio(warms: readonly { start: number; cost: number; calls: number }[], points: readonly Point[]): number | undefined {
	if (warms.length < MIN_SAMPLES || points.length < MIN_SAMPLES) return undefined;
	const line = fit(points.map((point) => ({ ...point, calls: 1 })));
	if (!line) return undefined;
	const ratios = warms.flatMap((warm) => { const inline = warm.calls * (line.a + line.b * warm.start); return inline > 0 ? [warm.cost / inline] : []; }).sort((x, y) => x - y);
	return ratios.length < MIN_SAMPLES ? undefined : ratios[Math.floor((ratios.length - 1) / 2)];
}

/** The points of every main session file modified in the window under the project folders of `main`, skipping the fork `sessions` folder and files over the size limit. */
export async function mainPoints(main: string, sessions: string, now: number): Promise<Record<string, Point[]>> {
	const out: Record<string, Point[]> = {};
	for (const dir of await fs.promises.readdir(main).catch(() => [])) {
		const folder = path.join(main, dir);
		if (folder === sessions) continue;
		for (const name of await fs.promises.readdir(folder).catch(() => [])) {
			const file = path.join(folder, name);
			const stat = await fs.promises.stat(file).catch(() => undefined);
			if (!stat?.isFile() || !name.endsWith(".jsonl") || now - stat.mtimeMs > WINDOW_MS || stat.size > MAX_BYTES) continue;
			for (const [model, points] of Object.entries(inlinePoints(await fs.promises.readFile(file, "utf8").catch(() => "")))) out[model] = [...(out[model] ?? []), ...points];
		}
	}
	return out;
}
