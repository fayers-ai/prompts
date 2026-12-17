// Shows a herdr-core terminal as working while background forks run, by reporting OSC 7501 status when main is idle.
// Env: HC_TERMINAL_ID (set in a herdr-core terminal)
import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent";
import { formatProgramStatus } from "@earendil-works/pi-tui";
import { detach } from "../core/detached.js";
import { registryOf } from "../pi-context/registry.ts";

export default function (pi: ExtensionAPI) {
	if (!process.env.HC_TERMINAL_ID) return;
	const registry = registryOf();
	let main: ExtensionContext | undefined;
	let shownWorking = false;
	const report = () => {
		const forksRun = registry.live().length > 0;
		// While main runs, pi reports its own state.
		if (!main?.isIdle()) shownWorking = false;
		else if (forksRun !== shownWorking) {
			shownWorking = forksRun;
			process.stdout.write(formatProgramStatus({ state: forksRun ? "working" : "idle", app: "pi", message: forksRun ? "Forks running" : undefined }));
		}
	};
	let stop: (() => void) | undefined;
	pi.on("session_start", (_event, ctx) => {
		main = ctx;
		stop?.();
		stop = registry.onChange(report);
		setTimeout(detach(report), 0);
	});
	// Pi reports done after this handler, so report again once it has.
	pi.on("agent_settled", () => void setTimeout(detach(report), 0));
	pi.on("session_shutdown", () => {
		stop?.();
		stop = undefined;
		main = undefined;
	});
}
