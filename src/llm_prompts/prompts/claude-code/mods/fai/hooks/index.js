// The one hooks module of the plugin: registers the hooks of each feature.
import { register as registerAfk, registerCommands as registerAfkCommands } from './afk/mode.js'
import { compactTurn, register as registerCompactNow, registerTools as registerCompactNowTools } from './compact/compact-now.js'
import { register as registerConsult, registerTools as registerConsultTools } from './consult.js'
import { landTurn, readerDenial, register as registerFork, registerTools as registerForkTools } from './agents/fork.js'
import { register as registerHideTools } from './hide-tools.js'
import { actionDenial } from './watchers/action-watch.js'
import { completeTurn, register as registerIdleCompact } from './idle-compact.js'
import { addNoYapState } from './no-yap.js'
import { addCacheNote, register as registerCacheMiss } from './notes/cache-miss.js'
import { addReplyNote, lintTurn } from './notes/reply-lint.js'
import { countTurn, register as registerStatus, registerTools as registerStatusTools, statusShortcut } from './status.js'
import { addWatcherNote, loadWatchers, register as registerWatcher, watchTurn } from './watchers/watcher.js'

export function register(on) {
  on('session.start', async ($, e, next) => {
    await registerConsultTools($)
    await registerCompactNowTools($)
    await registerStatusTools($)
    await registerAfkCommands($)
    await registerForkTools($)
    await loadWatchers($)
    return next(e)
  })
  on('turn.complete', async ($, e, next) => {
    countTurn(e)
    await completeTurn($, e)
    await landTurn($, e)
    await watchTurn($, e)
    await lintTurn($, e)
    await compactTurn($, e)
    return next(e)
  })
  on('prompt.submit', async ($, e, next) => (e.command ? next(e) : ((await statusShortcut($, e)) ?? next(addCacheNote(addReplyNote(addNoYapState(addWatcherNote(e))))))))
  registerStatus(on)
  registerAfk(on)
  registerConsult(on)
  registerCompactNow(on)
  on('tool.call', async ($, e, next) => readerDenial(e) ?? (await actionDenial($, e)) ?? next(e))
  registerFork(on)
  registerIdleCompact(on)
  registerHideTools(on)
  registerWatcher(on)
  registerCacheMiss(on)
}
