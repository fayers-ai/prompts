// Refuses a second session an issue that another live session's doing or waiting ask links, through one file per Claude Code process naming the issues those asks link. Env: XDG_STATE_HOME (default ~/.local/state)

// Prints the file of each other live process. $1 is the folder of the files, $2 the pid of this one.
const OTHERS = 'cd "$1" 2>/dev/null || exit 0; for f in *.json; do p=${f%.json}; [ "$p" != "$2" ] && kill -0 "$p" 2>/dev/null && cat "$f"; done; true'

let pid

async function claimsDir($) {
  return `${(await $.env.get('XDG_STATE_HOME')) || `${await $.env.get('HOME')}/.local/state`}/llm-prompts/work/claims`
}

async function ownPid($) {
  pid ??= (await $.process.run(['sh', '-c', 'echo $PPID'])).stdout.trim()
  return pid
}

/** Saves `held`, the `{ key, ref }` of each issue this session's doing and waiting asks link. */
export async function publish($, held) {
  const dir = await claimsDir($)
  const result = await $.process.run(['mkdir', '-p', dir])
  if (result.exitCode !== 0) throw new Error(`Cannot create claims directory: ${result.stderr}`)
  const temp = await $.process.run(['mktemp', `${dir}/.claim.XXXXXX`])
  if (temp.exitCode !== 0 || !temp.stdout.trim()) throw new Error(`Cannot create claim file: ${temp.stderr}`)
  const file = temp.stdout.trim()
  try {
    await $.fs.write(file, `${JSON.stringify({ session: await $.session.id(), held })}\n`)
    const moved = await $.process.run(['mv', '-f', file, `${dir}/${await ownPid($)}.json`])
    if (moved.exitCode !== 0) throw new Error(`Cannot publish claim: ${moved.stderr}`)
  } catch (error) {
    await $.process.run(['rm', '-f', file])
    throw error
  }
}

/** The error text naming the other live session whose doing or waiting ask links the issue `ref`, or undefined. */
export async function heldBy($, ref) {
  const { stdout } = await $.process.run(['sh', '-c', OTHERS, 'sh', await claimsDir($), await ownPid($)])
  for (const line of stdout.split('\n').filter(Boolean)) {
    let data
    try { data = JSON.parse(line) } catch { continue }
    const { session, held } = data
    const claim = held.find((each) => each.ref === ref)
    if (claim) return `${ref} is already held by session ${session}, ask ${claim.key}. Pick another issue`
  }
  return undefined
}
