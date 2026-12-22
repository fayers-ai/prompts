// Flags the failed tool calls of a lead session: classes each failure, drops one a later identical call fixed, marks one no later call acted on, and builds the note that lists them. Keep it free of pi, Claude Code and node: imports.
const CLASS_CHARS = 120
const VARIABLE_PART = /"[^"]*"|'[^']*'|`[^`]*`|\b(?:tier|tool|name) [^\s:]+|\d+/g
const GUARD_REFUSAL = /\bRECALLED MEMORY: this call matches a recall trigger|\b(?:again|force: true)\b[^\n]*\banyway\b|\bcosts more than it saves\b[^\n]*\bforce: true\b|\bMUST\b[^\n]*\bbefore running\b|\bMUST (?:run|use) (?:`[^`\n]+`|the `?[\w./-]+`? skill)/
const NO_MATCH_LAST_STAGE = /(?:^|\|)\s*(?:(?:grep|egrep|fgrep|rg|pgrep|diff|cmp|test|\[)\s|git(?:\s+(?:-C\s+\S+|-P|--no-pager))*\s+(?:grep\s|diff\s[^|]*(?:--quiet|--exit-code)(?:\s|$)|merge-base\s+--is-ancestor\s|rev-parse\s+--verify\s|cat-file\s+-e\s|ls-files\s+--error-unmatch\s))[^|]*$/
const SCORE_GATE = /\bscore\.py\b/
const QUOTED_OR_REDIRECT = /"(?:[^"\\]|\\.)*"|'[^']*'|\d*[<>]&\d+|\d*>&?-/g
const FORK_TOOLS = new Set(['fork', 'fork_resume', 'fork_steer', 'Agent', 'Task', 'SendMessage'])
const MEMORY_WRITE = /mcp__memory__(?:add_observations|create_entities|edit_observation|vote)/
const OWNING_WORK_ACTIONS = new Set(['add', 'link', 'start'])
const EXIT_LINE = /^Command exited with code (\d+)[ \t]*$/gm
const FIRST_STAGE = /\s*(?:\||&&|;).*$/s

/** @typedef {Record<string, unknown> | undefined} Input */
/** @typedef {{ toolName: string, input: Input, isError: boolean, text: string, details?: unknown, prefix?: string }} ToolResult */
/** @typedef {Map<string, { shown: string, count: number, isNew: boolean, call: string, exact: Map<string, number>, open: boolean, noted: boolean }>} Pending */

/** The readers of the host's shell exit line, a global pattern whose first group is the exit code. @param {RegExp} exitLine */
const exitReader = (exitLine) => {
  /** @param {string} text */
  const last = (text) => [...text.matchAll(exitLine)].at(-1)
  return {
    /** @param {string} text */
    code: (text) => last(text)?.[1],
    /** Whether the last exit line is code 1. @param {string} text */
    one: (text) => last(text)?.[1] === '1',
    /** Whether the output is only an optional count or `(no output)` and a last exit line of code 1. @param {string} text */
    bare: (text) => {
      const exit = last(text)
      return exit?.[1] === '1' && /^\s*(?:(?:\d+|\(no output\))\s*)?$/.test(text.slice(0, exit.index))
    },
  }
}

/** The command with quoted text and fd redirections masked, and command substitutions masked, so their `;`, `&` or `|` do not split it. @param {string} command */
const masked = (command) => {
  let out = command.trim().replace(QUOTED_OR_REDIRECT, '_').replace(/`[^`]*`/g, '_')
  for (let before = ''; before !== out; ) {
    before = out
    out = out.replace(/\$\([^()]*\)/g, '_')
  }
  return out
}

/** The masked command without a leading `cd <dir> &&`, whose failure prints an error and so still counts. @param {string} command */
const afterCd = (command) => masked(command).replace(/^cd\s+\S+\s*&&\s*/, '')

/**
 * The command that set the exit status, and its exit code. That is the last `;` or newline part's last pipe stage, past a closing `done` or `fi` and an opening `do` or `then`. Where the part chains with `&&` or `||` or runs under pipefail, any command of it could have failed, so it names the part's first one.
 * @param {string} command @param {string} text @param {string} prefix @param {ReturnType<typeof exitReader>} exit
 */
const bashClass = (command, text, prefix, exit) => {
  const part = (afterCd(command).split(/;|\n/).map((each) => each.trim().replace(/^(?:do|then|else)\s+/, '')).filter((each) => !/^(?:done|fi|esac|\})$/.test(each)).at(-1) ?? '').trim()
  const named = /&&|\|\|/.test(part) || /pipefail/.test(`${command} ${prefix}`) ? part : (part.split('|').at(-1) ?? '').trim()
  return `bash[${named.split(/[\s;&|]/)[0]}] exit ${exit.code(text) ?? '?'}`
}

/** The tool and its exact input, which a retry repeats to show a failure was a one-off. @param {string} toolName @param {Input} input */
const exactCall = (toolName, input) => `${toolName} ${JSON.stringify(input ?? {})}`

/** The exact calls of a codemode script's nested calls with this status. @param {unknown} details @param {string} status */
const nestedCalls = (details, status) =>
  (/** @type {{ calls?: { name: string, args: string, status: string }[] } | undefined} */ (details)?.calls ?? []).filter((each) => each.status === status).map((each) => exactCall(each.name, { args: each.args }))

/** The call a successful retry must repeat: a bash call's first stage after any `cd <dir> &&`, else the tool and its target path. @param {string} toolName @param {Input} input */
const callOf = (toolName, input) => (toolName === 'bash' ? afterCd(String(input?.command ?? '')).replace(FIRST_STAGE, '') : `${toolName} ${input?.path ?? input?.file_path ?? ''}`)

/** Whether a successful call starts, resumes or steers an agent (the fai fork tools, the host's steer tool or the native Agent, Task and SendMessage tools) or is a work add, link or start. @param {Set<string>} forkTools @param {string} toolName @param {Input} input */
const owns = (forkTools, toolName, input) => forkTools.has(toolName) || (toolName === 'work' && OWNING_WORK_ACTIONS.has(String(input?.action)))

/**
 * A single pipeline, after any leading `cd <dir> &&`, whose last stage is grep, rg, pgrep, diff, cmp, test, `[` or a git query (grep, diff --quiet, merge-base --is-ancestor, rev-parse --verify), that exits 1 and prints at most a count or `(no output)`, found nothing, which is an answer, not a fault.
 * A guard or hook refusal that asks to repeat the call anyway or to read a skill part first is a prompt, not a fault. A command list could mean an earlier failure, so it still counts, unless the last `;` or newline part is itself such a pipeline, or the list joins with `&&` and printed a count, which shows its last stage ran.
 * A `;` or newline list exits with its last part, so earlier output does not count when that part is such a pipeline.
 * A `score.py` call that printed `"pass": false` is the refine-plan gate working, not a fault.
 * A lone `diff` or `cmp` that exits 1 is benign whatever it prints, as it prints the differences.
 * `||`, pipefail (in the command or the shell prefix) or other output still count.
 * shortcut: escaped `|` or spaces and quoted command names are not parsed, so such a call may count or be skipped wrongly. Parse the command with a shell lexer if that shows up.
 * @param {string} command @param {string} text @param {string} prefix @param {ReturnType<typeof exitReader>} exit
 */
const isNoMatch = (command, text, prefix, exit) => {
  if (GUARD_REFUSAL.test(text)) return true
  if (SCORE_GATE.test(command) && /"pass": ?false/.test(text) && exit.one(text)) return true
  if (/^\s*(?:diff|cmp)\s[^;&|\n]*$/.test(afterCd(command)) && exit.one(text)) return true
  const exitOnly = exit.bare(text)
  const parts = afterCd(command).split(/;|\n/)
  if (!exitOnly && !(parts.length > 1 && exit.one(text))) return false
  const last = afterCd(parts.at(-1) ?? '')
  const bad = !exitOnly || !/^\s*\d/.test(text) ? /\|\||&|pipefail/ : /\|\||(?<!&)&(?!&)|pipefail/
  return !bad.test(`${last} ${/pipefail/.test(`${command} ${prefix}`) ? 'pipefail' : ''}`) && NO_MATCH_LAST_STAGE.test(exitOnly ? (afterCd(command).split(/&&|;|\n/).at(-1) ?? '') : last)
}

/** The raw error line, as the note shows it. @param {string} text */
function failureLine(text) {
  const line =
    /^Script error:\s*(.+)$/m.exec(text)?.[1] ??
    /^Script failed:\s*(.+)$/m.exec(text)?.[1] ??
    text.split('\n').find((each) => each.trim() && !/^(Script (failed|error|completed)|Wall time|Output:)/.test(each.trim())) ??
    text.split('\n')[0] ??
    ''
  return line.trim()
}

/** The tool and its error line (a codemode script's `Script error:` line, else the first line past its header) with quoted names, a name after `tier`, `tool` or `name`, and numbers cut out, so one fault gives one class. @param {string} toolName @param {string} text */
export function failureClass(toolName, text) {
  return `${toolName}: ${failureLine(text).replace(VARIABLE_PART, (part) => (/^[a-z]+ /.test(part) ? `${part.split(' ')[0]} _` : '_')).slice(0, CLASS_CHARS)}`
}

/** @param {unknown} value @returns {string[]} */
const texts = (value) => (typeof value === 'string' ? [value] : value && typeof value === 'object' ? Object.values(value).flatMap(texts) : [])

/** @param {string | undefined} steerTool @param {{ shown: string, count: number, isNew: boolean, open: boolean, covered: boolean }[]} entries */
const noteText = (steerTool, entries) =>
  [
    'Maintenance mode: failed tool calls since the last turn:',
    ...entries.map(({ shown, count, isNew, open, covered }) => `- ${isNew ? 'NEW ' : ''}${shown} (x${count})${open ? ', not acted on' : covered ? ', covered' : ''}`),
    ...(entries.some(({ isNew }) => isNew)
      ? [`MUST start an agent to investigate each NEW class, \`work add\` it, and track it to a fix. Do not only record it. Where an agent or ask already owns the class, steer that agent${steerTool ? ` with \`${steerTool}\`` : ''} or \`work link\` that ask instead, which marks the class covered.`]
      : []),
    ...(entries.some(({ open }) => open) ? ['MUST act on each failure marked not acted on in your next call: fix its cause and record the mistake and fix in memory, or hand it to an agent or work ask.'] : []),
  ].join('\n')

/** Drops each unnoted failure of these exact calls, and a class left with none, as the calls now work. @param {Pending} pending @param {Set<string>} known @param {string[]} exacts */
function dropRetried(pending, known, exacts) {
  for (const exact of exacts) {
    for (const [failure, each] of pending) {
      const repeats = each.exact.get(exact)
      if (each.noted || !repeats) continue
      each.exact.delete(exact)
      each.count -= repeats
      if (each.exact.size) continue
      pending.delete(failure)
      if (each.isNew) known.delete(failure)
    }
  }
}

/**
 * The failures of one session: `result` takes each tool result, `note` gives the note for the next turn, if any.
 * The host's `steerTool` is the tool its note names to steer an agent, with none named by default, and `exitLine` the global pattern, with the exit code as its first group, that reads a shell exit line. Each defaults to pi's.
 * @param {{ steerTool?: string, exitLine?: RegExp }} [host]
 */
export function failureWatch({ steerTool, exitLine = EXIT_LINE } = {}) {
  const exit = exitReader(exitLine)
  const forkTools = new Set(steerTool ? [...FORK_TOOLS, steerTool] : FORK_TOOLS)
  const known = new Set()
  const covered = new Set()
  /** @type {Pending} */
  let pending = new Map()

  /** @param {string} toolName @param {Input} input @param {unknown} details */
  const actOn = (toolName, input, details) => {
    dropRetried(pending, known, [exactCall(toolName, input), ...nestedCalls(details, 'ok')])
    const owned = owns(forkTools, toolName, input) ? texts(input).join('\n') : ''
    const wrote = MEMORY_WRITE.test(toolName)
    const call = callOf(toolName, input)
    for (const [failure, each] of pending) {
      const covers = [failure, each.shown].some((text) => owned.includes(text))
      if (covers) covered.add(failure)
      if (!(covers || wrote || each.call === call)) continue
      each.open = false
      if (each.noted && !covers) pending.delete(failure)
    }
  }

  /** Adds a failure to its class, counting a class an earlier note showed afresh. @param {string} failure @param {string} shown @param {string} call @param {string} exact */
  const record = (failure, shown, call, exact) => {
    const seen = pending.get(failure)
    const fresh = seen?.noted ? undefined : seen
    const repeats = new Map(fresh?.exact)
    repeats.set(exact, (repeats.get(exact) ?? 0) + 1)
    pending.set(failure, { shown, count: (fresh?.count ?? 0) + 1, isNew: seen?.isNew ?? !known.has(failure), call, exact: repeats, open: !covered.has(failure), noted: false })
    known.add(failure)
  }

  return {
    /** @param {ToolResult} result */
    result({ toolName, input, isError, text, details, prefix = '' }) {
      if (!isError) return actOn(toolName, input, details)
      const command = toolName === 'bash' ? String(input?.command ?? '') : ''
      if (isNoMatch(command, text, prefix, exit)) return
      const failure = command ? bashClass(command, text, prefix, exit) : failureClass(toolName, text)
      const shown = command ? failure : `${toolName}: ${failureLine(text).slice(0, CLASS_CHARS)}`
      record(failure, shown, callOf(toolName, input), nestedCalls(details, 'error')[0] ?? exactCall(toolName, input))
    },
    /** The note of the failures since the last turn, keeping the ones not acted on for the next. @returns {string | undefined} */
    note() {
      if (!pending.size) return undefined
      const entries = [...pending].map(([failure, each]) => ({ failure, ...each, isNew: each.isNew && !covered.has(failure) }))
      pending = new Map(entries.filter(({ open }) => open).map(({ failure, ...each }) => [failure, { ...each, isNew: false, noted: true }]))
      return noteText(steerTool, entries.map((each) => ({ ...each, covered: covered.has(each.failure) })))
    },
  }
}
