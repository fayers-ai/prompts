// Marks the session AFK from the afk skill until /back, which sends the handover notice. Shows AFK in the status line while the session is AFK, and keeps a pid file of it in the llm-prompts afk state folder for the review limits. Env: XDG_STATE_HOME (default ~/.local/state)
// Commands: /afk, /back
// Features: afk
import { afkNotice } from '../../core/afk/notice.js'

let afk = false

export const isAfk = () => afk

async function stateFile($, sessionId) {
  return `${(await $.env.get('XDG_STATE_HOME')) || `${await $.env.get('HOME')}/.local/state`}/llm-prompts/afk/${sessionId}.pid`
}

async function removeState($, sessionId) {
  await $.fs.remove(await stateFile($, sessionId)).catch(() => undefined)
}

export async function registerCommands($) {
  await $.command.register({ name: 'back', description: 'Turn AFK off' })
}

export async function submitAfk($, e) {
  if (e.command?.name !== 'afk') return
  afk = true
  const file = await stateFile($, await $.session.id())
  await $.process.run(['mkdir', '-p', file.slice(0, file.lastIndexOf('/'))], {})
  await $.fs.write(file, String((await $.process.hookEnv()).CLAUDE_PID))
  $.ui.invalidate('ui.render')
}

export function register(on) {
  on('command.run', { command: 'back' }, async ($) => {
    afk = false
    await removeState($, await $.session.id())
    $.ui.invalidate('ui.render')
    await $.session.append({ message: { type: 'user', name: 'fai.afk', content: [{ type: 'text', text: afkNotice(false) }] } })
    return { text: 'AFK off' }
  })
  on('session.end', async ($, e, next) => {
    await removeState($, e.sessionId)
    return next(e)
  })
  on('ui.render', { component: 'StatusLine' }, async ($, e, next) =>
    afk ? next({ ...e, props: { ...e.props, text: [e.props.text, 'AFK'].filter(Boolean).join('\n') } }) : next(e))
}
