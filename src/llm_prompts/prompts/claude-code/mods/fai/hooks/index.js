// The one hooks module of the plugin: registers the hooks of each feature.
import { register as registerAfk, registerCommands as registerAfkCommands } from './afk/mode.js'
import { compactTurn, register as registerCompactNow, registerTools as registerCompactNowTools } from './compact/compact-now.js'
import { register as registerConsult, registerTools as registerConsultTools } from './consult.js'
import { forkDenial, landTurn, register as registerFork, registerTools as registerForkTools } from './agents/fork.js'
import { addFailureNote, loadFailures, register as registerFailures } from './watchers/failures.js'
import { register as registerHideTools } from './hide-tools.js'
import { actionDenial } from './watchers/action-watch.js'
import { completeTurn, register as registerIdleCompact } from './idle-compact.js'
import { addNoYapState } from './no-yap.js'
import { addCacheNote, register as registerCacheMiss } from './notes/cache-miss.js'
import { addReplyNote, lintTurn } from './notes/reply-lint.js'
import { countTurn, pinnedAsks, register as registerStatus, registerTools as registerStatusTools, statusShortcut } from './status.js'
import { addWorkNote, landMerged, register as registerWork, registerTools as registerWorkTools } from './work/work.js'
import { logToolCall } from './usage/ledger.js'
import { addWatcherNote, loadWatchers, register as registerWatcher, watchTurn } from './watchers/watcher.js'

export function register(on) {
  on('session.start', async ($, e, next) => {
    await registerConsultTools($)
    await registerCompactNowTools($)
    await registerStatusTools($)
    await registerAfkCommands($)
    await registerForkTools($)
    await registerWorkTools($)
    await loadWatchers($)
    await loadFailures($)
    return next(e)
  })
  on('turn.complete', async ($, e, next) => {
    countTurn(e)
    await completeTurn($, e)
    await landTurn($, e)
    if (!e.agentId || e.agentId === 'main') await landMerged($)
    await watchTurn($, e)
    await lintTurn($, e)
    await compactTurn($, e)
    return next(e)
  })
  on('prompt.submit', async ($, e, next) => (e.command ? next(e) : ((await statusShortcut($, e)) ?? next(addWorkNote(addCacheNote(addReplyNote(addNoYapState(addWatcherNote(addFailureNote(e))))))))))
  registerStatus(on)
  registerAfk(on)
  registerConsult(on)
  registerCompactNow(on)
  on('tool.call', async ($, e, next) => {
    logToolCall($, e)
    return forkDenial(e) ?? (await actionDenial($, e)) ?? next(e)
  })
  registerFork(on)
  registerWork(on, pinnedAsks)
  registerIdleCompact(on)
  registerHideTools(on)
  registerWatcher(on)
  registerCacheMiss(on)
  registerFailures(on)
}
