// The one hooks module of the plugin: registers the hooks of each feature.
import { register as registerAfk, registerCommands as registerAfkCommands, submitAfk } from './afk/mode.js'
import { compactTurn, notePrompt, register as registerCompactNow, registerTools as registerCompactNowTools } from './compact/compact-now.js'
import { register as registerConsult, registerTools as registerConsultTools } from './consult.js'
import { landTurn, register as registerFork, registerTools as registerForkTools } from './agents/fork.js'
import { addFailureNote, loadFailures, register as registerFailures } from './watchers/failures.js'
import { register as registerHideTools } from './hide-tools.js'
import { register as registerToolChecks } from './checks/tool-call.js'
import { register as registerLongLinks } from './links/long-links.js'
import { completeTurn, register as registerIdleCompact } from './idle-compact.js'
import { addNoYapState } from './no-yap.js'
import { addCacheNote, checkStep } from './notes/cache-miss.js'
import { addReplyNote, lintTurn } from './notes/reply-lint.js'
import { countPrompt, saveTurn, timeStep } from './telemetry/session-stats.js'
import { countTurn, pinnedAsks, register as registerStatus, registerTools as registerStatusTools, statusShortcut } from './status.js'
import { addWorkNote, landMerged, register as registerWork, registerTools as registerWorkTools } from './work/work.js'
import { register as registerReplyQuote, tagPrompt } from './replies/quote.js'
import { addWatcherNote, loadWatchers, register as registerWatcher, watchPrompt, watchTurn } from './watchers/watcher.js'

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
    await saveTurn($, e)
    await completeTurn($, e)
    await landTurn($, e)
    if (!e.agentId || e.agentId === 'main') await landMerged($)
    await watchTurn($, e)
    await lintTurn($, e)
    await compactTurn($, e)
    return next(e)
  })
  on('prompt.submit', async ($, e, next) => {
    await countPrompt($)
    await submitAfk($, e)
    watchPrompt($, e)
    return e.command ? next(e) : ((await statusShortcut($, e)) ?? next(tagPrompt(addWorkNote(addCacheNote(addReplyNote(addNoYapState(addWatcherNote(addFailureNote(notePrompt(e))))))))))
  })
  on('turn.step', async function* ($, e, next) {
    const result = yield* timeStep($, e, next)
    await checkStep($, e, result)
    return result
  })
  registerStatus(on)
  registerAfk(on)
  registerConsult(on)
  registerCompactNow(on)
  registerToolChecks(on)
  registerFork(on)
  registerWork(on, pinnedAsks)
  registerIdleCompact(on)
  registerHideTools(on)
  registerLongLinks(on)
  registerWatcher(on)
  registerFailures(on)
  registerReplyQuote(on)
}
