// Runs delegated pi sessions as cache-sharing forks and workers, shows their results collapsed in the chat, lists them with the fork_list tool, restricts a delegate to its role and the top-level session to orchestration under --orchestrate, gives a cold worker AGENTS.reader.md (a team AGENTS.delegate.md) in place of AGENTS.md, and resumes its lost forks by itself after a reload, restart or crash of the same session.
// Tools: fork (params: agent, model, branch, base, target, from) (role: spawn-agent), fork_resume, fork_cancel (role: stop-agent), fork_steer, fork_list, reply, pause
// Commands: /forks (pick a background fork, view its transcript and steer it), /afk [note] (turn AFK on), /back (turn AFK off), /pause (stop all forks and processes and hold notes), /unpause (deliver the held notes)
// Features: afk, afk-limits, session-tmpdir, fork-context, fork-wake, writer-worktrees
// Keys: ctrl+shift+b (collapse or expand the background fork list), ctrl+shift+o (the same as /forks), ctrl+shift+y (toggle AFK)
// Config: llmPrompts.orchestrate.mcp in pi settings (array of MCP tool names or globs the top-level session may call under --orchestrate, besides mcp__memory__*)
// Config: llmPrompts.inlineGuard in pi settings ({tokens, commands, mcp}: the top-level session's context growth allowed inline since the last fork, ask_user or checkpoint rewind, default 25000 tokens, the shell command prefixes and MCP tool globs it does not count, default git push, gh pr, fai-prompts contribute and mcp__memory__*)
// Env: TMPDIR (set to a new `pi-tmp-*` directory per session and fork, removed when it ends), PI_CONTEXT_GATED (set in a delegated session whose parent took its fork slot, else the session takes one itself), PI_CONTEXT_CHILD (path of the handshake JSON `{role, worktree?, bridge?}`; set only in a delegated session), PI_CONTEXT_ROLE (`team` in a coordinator, the only delegate that forks), PI_CONTEXT_STATE_DIR (the root of runtime state such as fork run dirs, worktrees and AFK files, in place of `pi-context` in the pi agent directory)
import { getAgentDir, type ExtensionAPI, type ExtensionContext, type SessionEntry } from "@earendil-works/pi-coding-agent";
import { registerPause } from "./pause/index.ts";
import { registerAfkState } from "./afk-state.ts";
import { registerAutoApprove } from "./permission/auto-approve.ts";
import { afkOn, Background, registerBackgroundHooks, renderResults, RESULTS_TYPE } from "./background.ts";
import { readBridgeConfig, registerChildBridge, trackPrefix, useCacheKey, useLeadPrefix, useServersSection, useStubPrefix } from "./bridge.ts";
import { gateUngatedChild } from "./forks/child-gate.ts";
import { maxLive, maxReaders, registerFork, sweepFinished, worktreesRoot } from "./fork.ts";
import { prunePassively } from "./merge.ts";
import { registerWorkspaceProvider } from "./git/workspace.ts";
import { registerForkList } from "./forks/list.ts";
import { usePrefixCacheKey } from "./forks/cache/prefix-key.ts";
import { LiveView, registerLiveView } from "./live-view.ts";
import { registryOf } from "./registry.ts";
import { registerHeadlessAnswer } from "./headless/answer.ts";
import { registerReply } from "./reply.ts";
import { registerUserReply } from "./turn/user-reply.ts";
import { registerForkPicker } from "./transcript-view.ts";
import { pruneKept } from "./usage-sessions.ts";
import { childGuard, isTeam, readHandshake, registerDelegateRules, registerInlineGuard, registerOrchestrator } from "./roles.ts";
import { installedSetting } from "./installed.ts";
import { loadPerCore } from "./forks/slots.ts";
import { registerTeamWait } from "./guard/team-wait.ts";
import { keysOf } from "./work/rows.ts";
import { resumedAsk, sessionWork, workFull, workNote, workWakes } from "../work.ts";
import { branchOf } from "./branch.ts";
import { removeScratchTmp, useScratchTmp } from "./tmp/scratch.ts";
import { measureForks } from "./forks/measure/measured.ts";

export default function (pi: ExtensionAPI) {
	const scratchTmp = useScratchTmp();
	pi.on("session_shutdown", (event) => removeScratchTmp(scratchTmp, event?.reason));
	const background = new Background(pi);
	background.view = new LiveView(undefined, (run) => background.received(run), pi.events);
	const handshake = process.env.PI_CONTEXT_CHILD;
	pi.registerMessageRenderer(RESULTS_TYPE, renderResults);
	pi.registerFlag("orchestrate", { description: "Limit this session to delegating and coordinating work", type: "boolean", default: false });
	if (handshake) {
		pi.on("tool_call", childGuard(handshake));
		const { role, inherited, cacheKey, section } = readHandshake(handshake) ?? {};
		registerReply(pi, Boolean(role));
		if (role) gateUngatedChild(pi, role);
		if (!inherited) {
			registerDelegateRules(pi, role?.name ?? "writer");
			useStubPrefix(pi, handshake);
		} else useLeadPrefix(pi, handshake);
		if (cacheKey) useCacheKey(pi, cacheKey);
		if (isTeam()) {
			trackPrefix(pi);
			registerTeamWait(pi);
			registerBackgroundHooks(pi, background);
		}
		const bridge = readBridgeConfig(handshake);
		if (bridge) registerChildBridge(pi, bridge);
		if (section !== undefined) useServersSection(pi, section);
	} else {
		registerReply(pi, false);
		usePrefixCacheKey(pi);
		trackPrefix(pi);
		registerBackgroundHooks(pi, background);
		registerHeadlessAnswer(pi);
		registerUserReply(pi);
		let session: ExtensionContext | undefined;
		const afk = registerAfkState(pi, getAgentDir(), (ctx, prompts) => afkOn([...branchOf(ctx.sessionManager), ...prompts.map((content) => ({ type: "message", message: { role: "user", content } }) as SessionEntry)]), registerAutoApprove(pi, () => registryOf().live().map((run) => run.id)));
		background.capacity = { limit: (pool) => (pool === "reader" ? maxReaders() : maxLive()), workNote: () => (session ? workNote(session) : ""), afk: () => afk(), workFull: () => (session ? workFull(session) : false), target: () => installedSetting("afkTargetForks"), loadClosed: () => loadPerCore() > installedSetting("maxLoadPerCore"), queuedAsks: () => (session ? keysOf(sessionWork(session), "queued") : []), workWakes: () => (session ? workWakes(session) : false), resumedAsk: (next, run) => session && resumedAsk(session, next, run) };
		registerPause(pi, background);
		registerOrchestrator(pi);
		registerInlineGuard(pi);
		pi.on("session_start", (_event, ctx) => {
			session = ctx;
			sweepFinished();
			pruneKept(getAgentDir());
			measureForks(getAgentDir(), ctx);
			prunePassively(worktreesRoot(), ctx.cwd);
		});
	}
	registerWorkspaceProvider();
	const forks = registerFork(pi, undefined, background);
	registerForkList(pi, background.view);
	if (!handshake) registerForkPicker(pi, forks.steer, undefined, background.view);
	registerLiveView(pi, background.view);
}
