// Runs each action watcher (a custom watcher with `before` tools) on every call of those tools before the call runs, in a lead or delegate session.
// Sends the tool name and input to the watcher's cheap model. A finding over the confidence threshold, or a check that fails, asks the user to allow the call once through the permission prompt, and blocks it when the user denies it or the session is headless. The agent cannot allow it. A dry-run watcher only shows a notice. Records each call's usage with `pi.appendUsage`.
// Config: watchers (each custom watcher's name, label, flags, scope, enabled, model, dryRun and before) in pi-context/forks.json, from `[[watcher.custom]]` in config.toml or an overlay's watchers.toml
import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent";
import type { Api, Model, Usage } from "@earendil-works/pi-ai";
import { actionCall, checkAction, MAX_INPUT_CHARS, MAX_OUTPUT_TOKENS, type Watcher, watcherRegistry } from "../core/watcher/index.js";
import { isHeadless } from "../pi-context/headless/mode.ts";
import { installedValue, maintenanceOn } from "../pi-context/installed.ts";

/** The model lookup, model call and usage record a watcher's check of a call uses. */
const checkWith = (pi: ExtensionAPI, ctx: ExtensionContext, watcher: Watcher) => ({
	find: (name: string) => {
		const [provider, ...id] = name.split("/");
		return provider && id.length ? ctx.modelRegistry.find(provider, id.join("/")) : undefined;
	},
	ask: (model: Model<Api>, systemPrompt: string, call: string) =>
		ctx.modelRegistry.streamSimple(model, { systemPrompt, messages: [{ role: "user", content: call, timestamp: Date.now() }] }, { maxTokens: MAX_OUTPUT_TOKENS, cacheRetention: "none" }).result(),
	usage: (model: Model<Api>, usage: unknown) => pi.appendUsage({ kind: "watcher", provider: model.provider, model: model.id, usage: usage as Usage, note: watcher.name }),
});

export default function (pi: ExtensionAPI) {
	pi.on("tool_call", async (event, ctx) => {
		const watchers = watcherRegistry((key) => installedValue(key)).filter((watcher) => watcher.on && watcher.actions.includes(event.toolName) && (watcher.scope === "lead" || maintenanceOn(ctx.cwd)));
		if (!watchers.length) return undefined;
		const call = actionCall(event.toolName, event.input);
		const results = await Promise.all(watchers.map(async (watcher) => ({ watcher, lines: await checkAction(watcher, call, checkWith(pi, ctx, watcher)) })));
		for (const { watcher, lines } of results) if (watcher.dry && lines.length && ctx.hasUI) ctx.ui.notify(`would block: ${lines.join("\n")}`, "warning");
		const lines = results.flatMap(({ watcher, lines }) => (watcher.dry ? [] : lines));
		if (!lines.length) return undefined;
		if (!isHeadless(ctx) && (await ctx.ui.confirm("Allow this tool call once?", `${lines.join("\n")}\n\n${call.slice(0, MAX_INPUT_CHARS)}`))) return undefined;
		return { block: true, reason: `${lines.join("\n")}\nBlocked: only the user can allow this call, from the permission prompt. Do not retry it or work around it.` };
	});
}
