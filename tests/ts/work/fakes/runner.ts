import { EventEmitter } from "node:events";
import fs from "node:fs";
import path from "node:path";
import { stopServe } from "../../../../src/llm_prompts/prompts/pi/extensions/pi-context/work/proc/serve.ts";
import { runner } from "../../../../src/llm_prompts/prompts/pi/extensions/pi-context/work/proc/runner.ts";

const WATCH_TIMEOUT_EXIT = 124;
const HOLD_MS = 100;

type Fail = Error & { stdout: string; stderr: string; code: number };

/**
 * Stands in for the `fai-prompts watch` and `gh` processes the link reads run, with the state a test sets as files in `dir`:
 * lines.jsonl (what a watch prints for its refs), closing-<n> (the closing issue URLs `gh pr view <n>` prints, one per line), rc, broken, flaky, missing, quiet, down, limited, kinds and repo-names.
 * It logs each call to calls.log, streams.log and gh.log. `hold()` stops a read for HOLD_MS, or until the `release` it returns is called. `poke()` makes each running stream print the lines of its refs that changed.
 */
export function fakeRunner(dir: string) {
	const file = (name: string) => path.join(dir, name);
	const has = (name: string) => fs.existsSync(file(name));
	const read = (name: string) => (has(name) ? fs.readFileSync(file(name), "utf8") : "");
	const log = (name: string, line: string) => fs.appendFileSync(file(name), `${line}\n`);
	const fail = (stdout: string, stderr: string, code: number) => Object.assign(new Error(stderr || `exit ${code}`), { stdout, stderr, code }) as Fail;
	const matching = (refs: string[]) => read("lines.jsonl").split("\n").filter((line) => refs.some((ref) => line.includes(`"gh-pr ${ref}"`) || line.includes(`"gh-issue ${ref}"`)));
	const streams = new Set<() => void>();
	let gate: Promise<void> | undefined;

	const watch = async (args: string[], signal?: AbortSignal) => {
		const refs = args.slice(2, args.indexOf("--follow"));
		log("calls.log", args.join(" "));
		if (gate) await Promise.race([gate, new Promise((resolve) => signal?.addEventListener("abort", resolve))]);
		if (signal?.aborted) throw fail("", "aborted", 1);
		let stdout = "";
		for (const ref of refs) {
			if (ref === "o/r#9") throw fail(stdout, "", 1);
			if (ref === "o/r#8" && !has("flaky")) {
				fs.writeFileSync(file("flaky"), "");
				continue;
			}
			stdout += matching([ref]).map((line) => `${line}\n`).join("");
		}
		const code = Number(read("rc")) || WATCH_TIMEOUT_EXIT;
		throw fail(stdout, "", code);
	};

	const gh = async (args: string[]) => {
		log("gh.log", args[1]);
		if (args[0] === "pr") return { stdout: read(`closing-${args[2]}`), stderr: "" };
		if (args[0] === "repo") return { stdout: read("repo-names") || "real\nmemory\nprompts\n", stderr: "" };
		const limited = read("limited");
		if (limited) {
			if (limited !== "always") fs.writeFileSync(file("limited"), Number(limited) > 1 ? String(Number(limited) - 1) : "");
			if (limited === "always" || Number(limited) > 0) throw fail("", "gh: You have exceeded a secondary rate limit. (HTTP 403)", 1);
		}
		if (has("down")) throw fail("", "error connecting to api.github.com", 1);
		const repo = args[1].replace(/\/issues\/.*$/, "");
		if (read("missing").split("\n").includes(repo)) throw has("quiet") ? fail('{"message":"Not Found","status":"404"}', "", 1) : fail("", "gh: Not Found (HTTP 404)", 1);
		const kind = read("kinds").split("\n").find((line) => line.startsWith(`${repo} `))?.split(" ")[1];
		return { stdout: kind ? `https://github.com/${repo.replace(/^repos\//, "")}/${kind}/${args[1].split("/").at(-1)}\n` : "ok\n", stderr: "" };
	};

	/** A `fai-prompts watch serve` process: each add op on its stdin logs to streams.log and watches the refs in its args, each remove op drops them. */
	const stream = (args: string[], signal?: AbortSignal) => {
		log("streams.log", args.join(" "));
		const watched = new Map<string, { refs: string[]; previous: string }>();
		const stdin = { end: () => close(0), on() {}, write(text: string) {
			for (const line of text.split("\n").filter(Boolean)) {
				const op = JSON.parse(line) as { op: string; id: string; source: string; args: string[] };
				if (op.op === "remove") { watched.delete(op.id); continue; }
				log("streams.log", `${op.source} ${op.args.join(" ")}`);
				watched.set(op.id, { refs: op.args.slice(0, op.args.findIndex((arg) => arg.startsWith("--"))), previous: "" });
				setImmediate(poke);
			}
		} };
		const child = Object.assign(new EventEmitter(), { unref() {}, stdin, stdout: Object.assign(new EventEmitter(), { unref() {}, setEncoding() { return this; } }), stderr: Object.assign(new EventEmitter(), { setEncoding() { return this; } }) });
		let closed = false;
		const close = (code: number) => {
			if (closed) return;
			closed = true;
			streams.delete(poke);
			setImmediate(() => child.emit("close", code));
		};
		const poke = () => {
			if (closed || gate) return;
			if (has("broken")) return (child.stderr.emit("data", "watch: GitHub request failed (HTTP 404).\n"), close(1));
			for (const [id, entry] of watched) {
				const current = matching(entry.refs).map((line) => `${line.replace(/^\{/, `{"id":"${id}",`)}\n`).join("");
				if (current !== entry.previous) child.stdout.emit("data", current);
				entry.previous = current;
			}
		};
		streams.add(poke);
		signal?.addEventListener("abort", () => close(0));
		return child;
	};

	const original = { execFile: runner.execFile, spawn: runner.spawn };
	return {
		install() {
			runner.execFile = (async (command: string, args: string[], options: { signal?: AbortSignal }) => (command === "gh" ? gh(args) : watch(args, options.signal))) as unknown as typeof runner.execFile;
			runner.spawn = ((_command: string, args: string[], options: { signal?: AbortSignal }) => stream(args, options.signal)) as unknown as typeof runner.spawn;
		},
		restore() {
			Object.assign(runner, original);
			stopServe();
			gate = undefined;
		},
		poke: () => streams.forEach((poke) => poke()),
		hold() {
			let release = () => {};
			gate = new Promise((resolve) => (release = resolve));
			const timer = setTimeout(() => release(), HOLD_MS);
			return () => {
				clearTimeout(timer);
				gate = undefined;
				release();
			};
		},
	};
}
