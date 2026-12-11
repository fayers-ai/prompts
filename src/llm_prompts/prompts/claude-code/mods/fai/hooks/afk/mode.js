// Marks the session AFK from the afk skill until /back, which sends the handover notice. Shows AFK in the status line while the session is AFK.
import { afkNotice } from '../../core/afk/notice.js'

let afk = false

export const isAfk = () => afk

export async function registerCommands($) {
  await $.command.register({ name: 'back', description: 'Turn AFK off' })
}

export function register(on) {
  on('prompt.submit', { command: 'afk' }, async ($, e, next) => {
    afk = true
    $.ui.invalidate('ui.render')
    return next(e)
  })
  on('command.run', { command: 'back' }, async ($) => {
    afk = false
    $.ui.invalidate('ui.render')
    await $.session.append({ message: { type: 'user', name: 'fai.afk', content: [{ type: 'text', text: afkNotice(false) }] } })
    return { text: 'AFK off' }
  })
  on('ui.render', { component: 'StatusLine' }, async ($, e, next) =>
    afk ? next({ ...e, props: { ...e.props, text: [e.props.text, 'AFK'].filter(Boolean).join('\n') } }) : next(e))
}
