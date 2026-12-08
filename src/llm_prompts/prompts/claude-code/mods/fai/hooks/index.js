// The one hooks module of the plugin: registers the hooks of each feature.
import { register as registerConsult, registerTools as registerConsultTools } from './consult.js'
import { landTurn, register as registerFork, registerTools as registerForkTools } from './agents/fork.js'
import { register as registerHideTools } from './hide-tools.js'
import { completeTurn, register as registerIdleCompact } from './idle-compact.js'
import { register as registerNoYap } from './no-yap.js'
import { countTurn, register as registerStatus, registerTools as registerStatusTools } from './status.js'

export function register(on) {
  on('session.start', async ($, e, next) => {
    await registerConsultTools($)
    await registerStatusTools($)
    await registerForkTools($)
    return next(e)
  })
  on('turn.complete', async ($, e, next) => {
    countTurn(e)
    await completeTurn($, e)
    await landTurn($, e)
    return next(e)
  })
  registerStatus(on)
  registerNoYap(on)
  registerConsult(on)
  registerFork(on)
  registerIdleCompact(on)
  registerHideTools(on)
}
